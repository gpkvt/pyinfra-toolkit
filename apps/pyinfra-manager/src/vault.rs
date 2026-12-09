//! Integrated vault state and private subprocess transport.
use serde_json::{Value, json};
use std::fmt;
use std::io::Write;
use std::path::Path;
use std::process::{Command, Stdio};
use std::time::{Duration, Instant};

#[derive(Clone, Default)]
pub struct Private<T>(pub T);

/// Best-effort clearing of owned buffers before release. Volatile writes prevent
/// the compiler from eliminating the overwrite. GUI and OS copies are outside
/// this guarantee.
fn wipe_bytes(bytes: &mut [u8]) {
    for byte in bytes {
        // SAFETY: each byte is valid, exclusively borrowed writable memory.
        unsafe { std::ptr::write_volatile(byte, 0) };
    }
    std::sync::atomic::compiler_fence(std::sync::atomic::Ordering::SeqCst);
}

fn wipe_string(value: &mut String) {
    // SAFETY: zero bytes are valid UTF-8, and no length or capacity is changed.
    unsafe { wipe_bytes(value.as_mut_vec()) };
    value.clear();
}

fn wipe_value(value: &mut Value) {
    match value {
        Value::String(text) => wipe_string(text),
        Value::Array(values) => values.iter_mut().for_each(wipe_value),
        Value::Object(values) => {
            for (mut key, mut value) in std::mem::take(values) {
                wipe_string(&mut key);
                wipe_value(&mut value);
            }
        }
        _ => {}
    }
    *value = Value::Null;
}

#[derive(Clone, Default)]
pub struct SecretText(pub String);

impl fmt::Debug for SecretText {
    fn fmt(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
        formatter.write_str("[private vault data]")
    }
}

impl SecretText {
    pub fn clear(&mut self) {
        wipe_string(&mut self.0);
    }
}

impl Drop for SecretText {
    fn drop(&mut self) {
        self.clear();
    }
}

impl<T> fmt::Debug for Private<T> {
    fn fmt(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
        formatter.write_str("[private vault data]")
    }
}

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub enum CacheMode {
    Never,
    #[default]
    Idle,
    Session,
}

impl CacheMode {
    pub fn from_index(index: usize) -> Self {
        match index {
            0 => Self::Never,
            2 => Self::Session,
            _ => Self::Idle,
        }
    }

    pub fn index(self) -> usize {
        match self {
            Self::Never => 0,
            Self::Idle => 1,
            Self::Session => 2,
        }
    }
}

#[derive(Default)]
pub struct VaultSession {
    pub mode: CacheMode,
    pub password: SecretText,
    pub document: Option<Value>,
    pub revision: String,
    pub input: SecretText,
    pub dirty: bool,
    pub epoch: u64,
    pub timeout_index: usize,
    activity: Option<Instant>,
}

impl Drop for VaultSession {
    fn drop(&mut self) {
        if let Some(document) = &mut self.document {
            wipe_value(document);
        }
    }
}

impl VaultSession {
    pub fn lock(&mut self) {
        let mode = self.mode;
        let epoch = self.epoch.wrapping_add(1);
        let timeout_index = self.timeout_index;
        let mut locked = Self::default();
        locked.mode = mode;
        locked.epoch = epoch;
        locked.timeout_index = timeout_index;
        *self = locked;
    }

    pub fn touch(&mut self) {
        self.activity = Some(Instant::now());
    }

    pub fn remaining(&self) -> Option<Duration> {
        if self.mode == CacheMode::Session {
            return None;
        }
        self.activity.map(|last| {
            Duration::from_secs([900, 300, 1800, 3600][self.timeout_index.min(3)])
                .saturating_sub(last.elapsed())
        })
    }

    pub fn set_timeout(&mut self, index: usize) {
        self.timeout_index = index.min(3);
        self.touch();
    }

    pub fn has_unsaved(&self) -> bool {
        self.dirty
    }

    pub fn update_json(&mut self, input: SecretText) {
        self.dirty = self.document.as_ref().is_some_and(|document| {
            serde_json::from_str::<Value>(&input.0).map_or(true, |value| value != *document)
                || serde_json::to_string_pretty(document)
                    .is_ok_and(|text| text.trim() != input.0.trim())
        });
        self.input = input;
        self.touch();
    }

    pub fn mark_saved(&mut self) {
        if let Ok(value) = serde_json::from_str::<Value>(&self.input.0) {
            if let Some(document) = &mut self.document {
                wipe_value(document);
            }
            self.document = Some(value);
        }
        self.dirty = false;
        self.touch();
    }

    pub fn set_mode(&mut self, mode: CacheMode) {
        self.mode = mode;
        if mode == CacheMode::Never {
            self.password.clear();
        }
        self.touch();
    }

    pub fn accept_unlock(&mut self, mut result: Value) -> Result<(), String> {
        if !result["document"].is_object() {
            return Err("Invalid vault response".into());
        }
        let revision = result["revision"]
            .as_str()
            .ok_or("Missing vault revision")?;
        self.revision = revision.to_owned();
        if let Some(document) = &mut self.document {
            wipe_value(document);
        }
        self.document = Some(result["document"].take());
        self.dirty = false;
        self.input = SecretText(
            serde_json::to_string_pretty(self.document.as_ref().ok_or("Missing document")?)
                .map_err(|_| "Invalid vault JSON")?,
        );
        self.touch();
        Ok(())
    }

    pub fn request(&mut self, save: bool) -> Private<Value> {
        let request = if save {
            json!({"action":"save", "password":self.password.0, "revision":self.revision,
                   "document":self.input.0})
        } else {
            json!({"action":"unlock", "password":self.password.0})
        };
        if self.mode == CacheMode::Never {
            self.password.clear();
        }
        self.touch();
        Private(request)
    }
}

pub async fn exchange(root: String, mut request: Private<Value>) -> Result<Private<Value>, String> {
    tokio::task::spawn_blocking(move || {
        let mut child = Command::new("python3")
            .args(["-I", "-c", include_str!("../backend/vault.py")])
            .arg(Path::new(&root))
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::null())
            .spawn()
            .map_err(|_| "Cannot start vault backend")?;
        let mut bytes = serde_json::to_vec(&request.0).map_err(|_| "Invalid vault request")?;
        wipe_value(&mut request.0);
        let written = child
            .stdin
            .take()
            .ok_or("Missing vault pipe")?
            .write_all(&bytes);
        wipe_bytes(&mut bytes);
        let mut output = child
            .wait_with_output()
            .map_err(|_| "Vault backend failed")?;
        written.map_err(|_| "Vault request failed")?;
        if !output.status.success() {
            wipe_bytes(&mut output.stdout);
            return Err("Vault backend failed".to_owned());
        }
        let parsed = serde_json::from_slice(&output.stdout);
        wipe_bytes(&mut output.stdout);
        let result: Value = parsed.map_err(|_| "Invalid vault response")?;
        if let Some(error) = result["error"].as_str() {
            return Err(error.to_owned());
        }
        Ok(Private(result))
    })
    .await
    .map_err(|_| "Vault worker failed".to_owned())?
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn native_json_edits_and_lock() {
        let mut session = VaultSession::default();
        session
            .accept_unlock(json!({"document":{"shared":{"token":"synthetic"}},"revision":"r"}))
            .unwrap();
        assert!(!session.has_unsaved());
        session.update_json(SecretText("{invalid".into()));
        assert!(session.has_unsaved());
        assert_eq!(session.request(true).0["document"], "{invalid");
        session.update_json(SecretText(r#"{"shared":{"token":"changed"}}"#.into()));
        assert!(session.has_unsaved());
        session.mark_saved();
        assert!(!session.has_unsaved());
        assert_eq!(
            session.document.as_ref().unwrap()["shared"]["token"],
            "changed"
        );
        session.lock();
        assert!(session.document.is_none());
        assert!(session.input.0.is_empty());
    }

    #[test]
    fn clearing_owned_buffers_and_disabling_cache() {
        let mut secret = SecretText("synthetic-value".into());
        secret.clear();
        assert!(secret.0.is_empty());
        let mut value = json!({"nested":["synthetic",{"key":"value"}]});
        wipe_value(&mut value);
        assert!(value.is_null());
        let mut session = VaultSession::default();
        session.set_mode(CacheMode::Never);
        session.password = SecretText("synthetic".into());
        let mut request = session.request(false);
        assert!(session.password.0.is_empty());
        assert_eq!(request.0["password"], "synthetic");
        wipe_value(&mut request.0);
    }

    #[test]
    fn debug_does_not_expose_values() {
        let data = json!({"shared":{"key":"synthetic-private"}});
        assert!(!format!("{:?}", Private(data)).contains("synthetic-private"));
        assert!(
            !format!("{:?}", SecretText("synthetic-private".into())).contains("synthetic-private")
        );
    }
}
