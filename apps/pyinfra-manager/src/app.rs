//! Main COSMIC application model for Pyinfra Manager.
use cosmic::iced::Length;
use cosmic::prelude::*;
use cosmic::widget;
use std::io::Write;
use std::os::unix::fs::OpenOptionsExt;
use std::path::PathBuf;
use std::process::{Output, Stdio};

fn repository_root(path: &std::path::Path, entries: &[String; 2]) -> Result<PathBuf, String> {
    let root = path.canonicalize().map_err(|error| {
        format!(
            "Cannot access project directory {}: {error}",
            path.display()
        )
    })?;
    for (index, candidates) in [
        &["inventory.py", "hosts.py"][..],
        &["deploy.py", "deployment.py", "site.py"][..],
    ]
    .iter()
    .enumerate()
    {
        if !entries[index].is_empty() {
            let path = root.join(&entries[index]);
            if path.extension().and_then(|value| value.to_str()) != Some("py")
                || !path.is_file()
                || !path
                    .canonicalize()
                    .is_ok_and(|path| path.starts_with(&root))
            {
                return Err("Invalid Pyinfra project entrypoint".into());
            }
            continue;
        }
        let valid = |name: &&str| {
            let path = root.join(name);
            path.is_file()
                && path
                    .canonicalize()
                    .is_ok_and(|path| path.starts_with(&root))
        };
        if !valid(&candidates[0]) && candidates.iter().filter(|name| valid(name)).count() != 1 {
            return Err(format!(
                "Invalid Pyinfra project: missing or ambiguous entrypoint in {}",
                root.display()
            ));
        }
    }
    Ok(root)
}
fn project_config_file() -> Option<PathBuf> {
    let base = std::env::var_os("XDG_CONFIG_HOME")
        .map(PathBuf::from)
        .or_else(|| std::env::var_os("HOME").map(|home| PathBuf::from(home).join(".config")))?;
    Some(base.join("pyinfra-manager").join("repository"))
}
fn saved_projects(file: &std::path::Path) -> serde_json::Value {
    std::fs::read_to_string(file)
        .ok()
        .and_then(|source| serde_json::from_str(&source).ok())
        .filter(serde_json::Value::is_object)
        .unwrap_or_else(|| serde_json::json!({}))
}

fn remembered_entries(file: &std::path::Path, root: &std::path::Path) -> [String; 2] {
    let data = saved_projects(file);
    serde_json::from_value(data["projects"][root.to_string_lossy().as_ref()].clone())
        .unwrap_or_default()
}

fn remember_project(root: &std::path::Path, entries: &[String; 2]) -> Result<(), String> {
    let file = project_config_file().ok_or("No configuration directory available")?;
    save_project(&file, root, entries)
}

fn save_project(
    file: &std::path::Path,
    root: &std::path::Path,
    entries: &[String; 2],
) -> Result<(), String> {
    let parent = file.parent().ok_or("Invalid configuration path")?;
    std::fs::create_dir_all(parent).map_err(|error| error.to_string())?;
    if file.is_symlink() {
        return Err("Refusing to overwrite symlinked project preferences".into());
    }
    let mut data = saved_projects(file);
    if !data["projects"].is_object() {
        data["projects"] = serde_json::json!({});
    }
    data["last"] = serde_json::json!(root);
    data["projects"][root.to_string_lossy().as_ref()] = serde_json::json!(entries);
    let source = serde_json::to_string_pretty(&data).map_err(|error| error.to_string())?;
    if std::fs::read_to_string(file).ok().as_deref() == Some(source.as_str()) {
        return Ok(());
    }
    let nonce = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map_err(|error| error.to_string())?
        .as_nanos();
    let temporary = parent.join(format!(".repository.{}.{nonce}", std::process::id()));
    let mut stream = std::fs::OpenOptions::new()
        .write(true)
        .create_new(true)
        .mode(0o600)
        .open(&temporary)
        .map_err(|error| error.to_string())?;
    let result = stream
        .write_all(source.as_bytes())
        .and_then(|_| stream.sync_all())
        .and_then(|_| std::fs::rename(&temporary, file));
    if result.is_err() {
        let _ = std::fs::remove_file(temporary);
    }
    result.map_err(|error| error.to_string())
}

fn discover_project() -> Option<(PathBuf, [String; 2])> {
    let mut candidates = Vec::new();
    if let Some(path) = std::env::var_os("PYINFRA_REPOSITORY") {
        candidates.push(PathBuf::from(path));
    }
    let source = project_config_file().and_then(|file| std::fs::read_to_string(file).ok());
    let preferences: Value = source
        .as_ref()
        .and_then(|value| serde_json::from_str(value).ok())
        .unwrap_or(Value::Null);
    if let Some(last) = preferences["last"].as_str() {
        candidates.push(PathBuf::from(last));
    } else if let Some(source) = source.filter(|value| !value.trim().is_empty()) {
        candidates.push(PathBuf::from(source.trim()));
    }
    if let Ok(path) = std::env::current_dir() {
        candidates.push(path);
    }
    for candidate in candidates {
        for ancestor in candidate.ancestors() {
            if let Ok(canonical) = ancestor.canonicalize() {
                let entries = serde_json::from_value(
                    preferences["projects"][canonical.to_string_lossy().as_ref()].clone(),
                )
                .unwrap_or_default();
                if let Ok(root) = repository_root(&canonical, &entries) {
                    return Some((root, entries));
                }
            }
        }
    }
    None
}

use tokio::process::Command;
use tokio::sync::oneshot;

use crate::vault::{self, CacheMode, Private, SecretText, VaultSession};
use cosmic::widget::nav_bar;
use serde_json::Value;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Page {
    Overview,
    Settings,
    Secrets,
    Deploy,
    Diagnostics,
}

impl Page {
    fn commands(self) -> &'static [&'static str] {
        match self {
            Self::Overview => &["overview", "model-status"],
            Self::Diagnostics => &["project-analysis", "model-status", "description-quality"],
            Self::Deploy => &["catalog", "targets", "project-analysis", "model-status"],
            Self::Settings => &[
                "settings-catalog",
                "config-files",
                "project-analysis",
                "model-status",
            ],
            Self::Secrets => &["vault-capabilities"],
        }
    }
}

#[derive(Default)]
struct PageFeedback {
    overview: String,
    settings: String,
    secrets: String,
    deploy: String,
    diagnostics: String,
}

impl PageFeedback {
    fn get(&self, page: Page) -> &str {
        match page {
            Page::Overview => &self.overview,
            Page::Settings => &self.settings,
            Page::Secrets => &self.secrets,
            Page::Deploy => &self.deploy,
            Page::Diagnostics => &self.diagnostics,
        }
    }

    fn set(&mut self, page: Page, output: String) {
        *match page {
            Page::Overview => &mut self.overview,
            Page::Settings => &mut self.settings,
            Page::Secrets => &mut self.secrets,
            Page::Deploy => &mut self.deploy,
            Page::Diagnostics => &mut self.diagnostics,
        } = output;
    }
}

#[derive(Debug, Clone)]
pub enum Message {
    ProjectPathChanged(String),
    InventoryPathChanged(String),
    DeploymentPathChanged(String),
    OpenCheckout,
    HostSelected(String, bool),
    SelectAllHosts(bool),
    SelectGroup(String, bool),
    SearchHosts(String),
    ShowDeploymentResults(bool),
    ReviewTargets,
    SelectMatchingHosts,
    HostPage(usize),
    TaskSelected(String),
    SelectAllTasks,
    ToggleTaskPicker,
    CloseTaskPicker,
    RemoveTask(String),
    SearchTasks(String),
    GenerateDescription,
    RegenerateDescription(String),
    ToggleDescriptionDetails(String),
    ToggleDescriptionQuality,
    GenerateProjectAdvice(bool),
    ExplainFailure(bool),
    RefreshModelStatus,
    AiSetupOpen,
    AiSetupClose,
    AiSetupNext,
    AiSetupBack,
    AiSetupModel(String),
    AiSetupTest,
    AiSetupDownload,
    AiSetupSave,
    AiSetupDisable,
    AiSetupFinished(u8, Result<Value, String>),
    CancelOperation,
    Preview,
    RequestApply,
    ConfirmApply,
    CancelApply,
    SettingChanged(String, String),
    SaveSettings,
    ListInput(String, cosmic::widget::text_editor::Action),
    EditListItem(String, usize),
    RemoveListItem(String, usize),
    AddListItems(String),
    CancelListEdit(String),
    SearchSettings(String),
    ToggleSettingsGroup(String),
    CollapseSettingsGroups,
    ToggleList(String),
    ToggleJsonEditor(String),
    JsonInput(String, cosmic::widget::text_editor::Action),
    StageJson(String),
    ToggleAdvancedSettings,
    ToggleSettingReferences,
    DismissFeedback,
    ResetSettings,
    OpenConfig(String, String),
    ValidateSettings,
    CheckConfigurationDrift,
    VaultEdit,
    VaultCreate,
    VaultPassword(SecretText),
    VaultCache(usize),
    VaultTimeout(usize),
    VaultDiscard,
    VaultCancelDiscard,
    VaultUnlock,
    VaultSave,
    VaultLock,
    VaultJson(Private<cosmic::widget::text_editor::Action>),
    VaultTick(u64),
    VaultFinished(bool, u64, Result<Private<Value>, String>),
    Loaded(u64, Page, Result<Vec<Value>, String>),
    Finished(Page, Result<String, String>),
    AdviceFinished(Page, Result<Value, String>),
    DeploymentFinished(Result<Value, String>),
}

fn allowed_during_operation(message: &Message) -> bool {
    matches!(
        message,
        Message::Loaded(..)
            | Message::Finished(..)
            | Message::AdviceFinished(..)
            | Message::DeploymentFinished(..)
            | Message::CancelOperation
            | Message::AiSetupFinished(..)
            | Message::VaultFinished(..)
            | Message::VaultTick(..)
            | Message::ShowDeploymentResults(..)
            | Message::DismissFeedback
            | Message::ToggleSettingsGroup(..)
            | Message::ToggleList(..)
            | Message::ToggleAdvancedSettings
            | Message::ToggleSettingReferences
            | Message::ToggleDescriptionDetails(..)
            | Message::ToggleDescriptionQuality
            | Message::CollapseSettingsGroups
            | Message::SearchSettings(..)
    )
}

pub struct AppModel {
    core: cosmic::Core,
    nav: nav_bar::Model,
    page: Page,
    body_scroll: widget::Id,
    project_path: String,
    entry_paths: [String; 2],
    active_entries: [String; 2],
    checkout: String,
    generation: u64,
    loading: bool,
    running: bool,
    running_label: String,
    cancel_operation: Option<oneshot::Sender<()>>,
    feedback: PageFeedback,
    confirm_apply: bool,
    hosts: Vec<String>,
    selected_hosts: Vec<String>,
    host_groups: std::collections::BTreeMap<String, Vec<String>>,
    host_warnings: Vec<String>,
    host_search: String,
    show_deployment_results: bool,
    review_targets: bool,
    host_page: usize,
    hosts_initialized: bool,
    catalog: Vec<Value>,
    selected: Vec<String>,
    all_tasks: bool,
    search: String,
    picker_open: bool,
    settings: Vec<Value>,
    config_files: Value,
    setting_edits: std::collections::BTreeMap<String, String>,
    list_inputs:
        std::collections::BTreeMap<String, cosmic::widget::text_editor::Content<cosmic::Renderer>>,
    list_editing: std::collections::BTreeMap<String, usize>,
    json_inputs:
        std::collections::BTreeMap<String, cosmic::widget::text_editor::Content<cosmic::Renderer>>,
    settings_search: String,
    settings_open: Vec<String>,
    lists_open: Vec<String>,
    advanced_settings_open: bool,
    show_setting_references: bool,
    overview: Value,
    project_analysis: Value,
    description_quality: Value,
    quality_details_open: bool,
    description_details_open: Vec<String>,
    model_status: String,
    ai_setup_step: Option<u8>,
    ai_setup_model: String,
    ai_setup_models: Vec<Value>,
    ai_setup_engine: bool,
    ai_setup_override: bool,
    ai_setup_tested: bool,
    ai_setup_download_ready: bool,
    ai_setup_resources: String,
    ai_setup_feedback: String,
    project_advice: String,
    deployment_advice: String,
    deployment_output: String,
    last_deployment_analysis: Value,
    vault: Value,
    vault_session: VaultSession,
    vault_editor: cosmic::widget::text_editor::Content<cosmic::Renderer>,
    vault_discard: Option<u8>,
}

fn refresh_setting_descriptions(settings: &mut [Value], catalog: &Value) {
    // Update presentation fields without replacing the snapshot used to validate
    // pending edits or changing the user's staged values.
    let descriptions: std::collections::BTreeMap<&str, &Value> = catalog
        .as_array()
        .into_iter()
        .flatten()
        .filter_map(|row| Some((row["id"].as_str()?, row)))
        .collect();
    for setting in settings {
        if let Some(row) = setting["id"].as_str().and_then(|id| descriptions.get(id)) {
            for field in [
                "description",
                "description_status",
                "description_sources",
                "description_conflicts",
                "description_last_failure",
            ] {
                setting[field] = row[field].clone();
            }
        }
    }
}

fn description_status_label(status: &str) -> &str {
    match status {
        "documented" => "Documented",
        "cached" | "generated" => "AI suggestion available",
        "no-evidence" => "No matched task usage",
        "insufficient-evidence" => "Model could not establish purpose",
        "not-cached" => "Not yet generated",
        "disabled" => "AI disabled",
        "unavailable" => "AI unavailable",
        "invalid-output" => "Invalid answer",
        "timeout" => "Inference timed out",
        "engine-error" => "Inference server error",
        _ => status,
    }
}

fn description_sources<'a>(value: &'a Value, key: &str) -> Vec<&'a str> {
    value[key]
        .as_array()
        .into_iter()
        .flatten()
        .filter_map(Value::as_str)
        .collect()
}

fn can_regenerate_description(setting: &Value) -> bool {
    setting["description_status"]
        .as_str()
        .is_some_and(|status| status != "documented" && status != "no-evidence")
        && !description_sources(setting, "description_sources").is_empty()
}

fn description_quality_summary(report: &Value) -> String {
    if let Some(error) = report["error"].as_str() {
        return error.to_owned();
    }
    let Some(counts) = report["counts"].as_object() else {
        return "Description quality report not available.".into();
    };
    let mut lines: Vec<String> = counts
        .iter()
        .map(|(status, count)| {
            format!(
                "{}: {}",
                description_status_label(status),
                count.as_u64().unwrap_or(0)
            )
        })
        .collect();
    for (field, label) in [
        ("conflicts", "Documentation conflicts"),
        ("failures", "Failed attempts"),
    ] {
        lines.push(format!(
            "{label}: {}",
            report[field].as_array().map_or(0, Vec::len)
        ));
    }
    lines.join("\n")
}

fn description_quality_details(report: &Value) -> String {
    if report["counts"].as_object().is_none() {
        return description_quality_summary(report);
    }
    let mut lines = Vec::new();
    for (field, label) in [
        ("missing", "Missing descriptions"),
        ("conflicts", "Documentation conflicts"),
        ("failures", "Failed attempts"),
    ] {
        if let Some(entries) = report[field].as_array() {
            if entries.is_empty() {
                continue;
            }
            lines.push(label.to_owned());
            for item in entries {
                let path = item["path"].as_str().unwrap_or("Unknown setting");
                let detail = item["status"]
                    .as_str()
                    .map(description_status_label)
                    .map(str::to_owned)
                    .unwrap_or_else(|| description_sources(item, "sources").join(", "));
                lines.push(format!("  {path}: {detail}"));
            }
        }
    }
    if lines.is_empty() {
        "No missing descriptions, detected conflicts or recorded failures.".into()
    } else {
        lines.join("\n")
    }
}

fn matching_settings<'a>(
    settings: &'a [Value],
    query: &str,
) -> std::collections::BTreeMap<&'a str, Vec<&'a Value>> {
    let query = query.trim().to_lowercase();
    let mut scopes = std::collections::BTreeMap::<&str, Vec<&Value>>::new();
    for setting in settings {
        if query.is_empty()
            || ["scope", "group", "label", "description", "path"]
                .iter()
                .any(|key| {
                    setting[*key]
                        .as_str()
                        .unwrap_or("")
                        .to_lowercase()
                        .contains(&query)
                })
        {
            scopes
                .entry(setting["scope"].as_str().unwrap_or(""))
                .or_default()
                .push(setting);
        }
    }
    scopes
}

fn settings_subgroups<'a>(
    settings: &[&'a Value],
) -> std::collections::BTreeMap<&'a str, Vec<&'a Value>> {
    let mut groups = std::collections::BTreeMap::<&str, Vec<&Value>>::new();
    for &setting in settings {
        let path = setting["path"].as_str().unwrap_or("");
        let group = path.rsplit_once('.').map_or("", |(parent, _)| parent);
        groups.entry(group).or_default().push(setting);
    }
    groups
}

fn settings_subgroup_key(scope: &str, group: &str) -> String {
    format!("{scope}\0{group}")
}

fn toggle_settings_scope(open: &mut Vec<String>, scope: String) {
    if open.contains(&scope) {
        open.retain(|item| item != &scope);
    } else {
        open.push(scope);
    }
}

const COLLAPSED_LIST_LIMIT: usize = 6;

fn list_expanded(count: usize, explicitly_open: bool) -> bool {
    count <= COLLAPSED_LIST_LIMIT || explicitly_open
}

fn setting_text(setting: &Value) -> String {
    let value = &setting["value"];
    if value.is_null() {
        String::new()
    } else {
        value
            .as_str()
            .map(str::to_owned)
            .unwrap_or_else(|| value.to_string())
    }
}

fn setting_edit_value(setting: &Value, raw: &str) -> Result<Value, String> {
    if setting["editable"].as_bool() != Some(true) {
        return Err("Read-only setting; use the external editor".into());
    }
    let kind = setting["kind"].as_str().unwrap_or("");
    if raw.is_empty() && setting["default"].is_null() {
        return Ok(Value::Null);
    }
    if matches!(kind, "mapping" | "json") {
        return Ok(Value::String(raw.into()));
    }
    if matches!(kind, "boolean" | "integer" | "number" | "list") {
        serde_json::from_str(raw).map_err(|_| format!("Invalid value for {}", setting["label"]))
    } else {
        Ok(Value::String(raw.into()))
    }
}

fn list_items(raw: &str) -> Vec<String> {
    serde_json::from_str(raw).unwrap_or_default()
}

struct StrictJson(Value);

impl<'de> serde::Deserialize<'de> for StrictJson {
    fn deserialize<D: serde::Deserializer<'de>>(deserializer: D) -> Result<Self, D::Error> {
        struct JsonVisitor;

        impl<'de> serde::de::Visitor<'de> for JsonVisitor {
            type Value = StrictJson;

            fn expecting(&self, formatter: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
                formatter.write_str("JSON without duplicate keys")
            }

            fn visit_bool<E: serde::de::Error>(self, value: bool) -> Result<Self::Value, E> {
                Ok(StrictJson(Value::Bool(value)))
            }

            fn visit_i64<E: serde::de::Error>(self, value: i64) -> Result<Self::Value, E> {
                Ok(StrictJson(Value::from(value)))
            }

            fn visit_u64<E: serde::de::Error>(self, value: u64) -> Result<Self::Value, E> {
                Ok(StrictJson(Value::from(value)))
            }

            fn visit_f64<E: serde::de::Error>(self, value: f64) -> Result<Self::Value, E> {
                serde_json::Number::from_f64(value)
                    .map(|number| StrictJson(Value::Number(number)))
                    .ok_or_else(|| E::custom("Non-finite number"))
            }

            fn visit_str<E: serde::de::Error>(self, value: &str) -> Result<Self::Value, E> {
                Ok(StrictJson(Value::String(value.into())))
            }

            fn visit_unit<E: serde::de::Error>(self) -> Result<Self::Value, E> {
                Ok(StrictJson(Value::Null))
            }

            fn visit_seq<A: serde::de::SeqAccess<'de>>(
                self,
                mut seq: A,
            ) -> Result<Self::Value, A::Error> {
                let mut values = Vec::new();
                while let Some(StrictJson(value)) = seq.next_element()? {
                    values.push(value);
                }
                Ok(StrictJson(Value::Array(values)))
            }

            fn visit_map<A: serde::de::MapAccess<'de>>(
                self,
                mut map: A,
            ) -> Result<Self::Value, A::Error> {
                let mut values = serde_json::Map::new();
                while let Some((key, StrictJson(value))) = map.next_entry::<String, StrictJson>()? {
                    if values.insert(key, value).is_some() {
                        return Err(serde::de::Error::custom("Duplicate JSON key"));
                    }
                }
                Ok(StrictJson(Value::Object(values)))
            }
        }

        deserializer.deserialize_any(JsonVisitor)
    }
}

fn strict_json(raw: &str) -> Option<Value> {
    serde_json::from_str::<StrictJson>(raw)
        .ok()
        .map(|value| value.0)
}

fn mapping_tag_value(value: &Value) -> bool {
    match value {
        Value::Object(_) => false,
        Value::Array(items) => items
            .iter()
            .all(|item| !item.is_array() && !item.is_object()),
        _ => true,
    }
}

fn mapping_tag_key(key: &str) -> bool {
    !key.is_empty()
        && key
            .chars()
            .all(|ch| ch.is_ascii_alphanumeric() || "_@.:/+%-".contains(ch))
}

fn mapping_items(raw: &str) -> Vec<String> {
    serde_json::from_str::<serde_json::Map<String, Value>>(raw)
        .unwrap_or_default()
        .into_iter()
        .map(|(key, value)| format!("{key} = {value}"))
        .collect()
}

fn mapping_value(items: &[String]) -> Option<Value> {
    let mut result = serde_json::Map::new();
    for item in items {
        let (key, raw) = item.split_once('=')?;
        let key = key.trim();
        if !mapping_tag_key(key) || result.contains_key(key) {
            return None;
        }
        let value = strict_json(raw.trim())?;
        if !mapping_tag_value(&value) {
            return None;
        }
        result.insert(key.into(), value);
    }
    Some(Value::Object(result))
}

fn apply_list_input(items: &mut Vec<String>, input: &str, editing: Option<usize>) -> bool {
    let mut additions = Vec::new();
    for line in input.lines().map(str::trim).filter(|line| !line.is_empty()) {
        if !additions.iter().any(|item| item == line) {
            additions.push(line.to_owned());
        }
    }
    if additions.is_empty() {
        return false;
    }
    if let Some(index) = editing {
        if index >= items.len() || additions.len() != 1 {
            return false;
        }
        let value = additions.remove(0);
        if items
            .iter()
            .enumerate()
            .any(|(i, item)| i != index && item == &value)
        {
            return false;
        }
        items[index] = value;
    } else {
        for value in additions {
            if !items.contains(&value) {
                items.push(value);
            }
        }
    }
    true
}

fn deployment_ready(busy: bool, hosts: &[String], all_tasks: bool, tasks: &[String]) -> bool {
    !busy && !hosts.is_empty() && (all_tasks || !tasks.is_empty())
}

fn deployment_args(hosts: &[String], selection: &str, apply: bool) -> Vec<String> {
    let mut args = vec!["run".into()];
    args.extend(hosts.iter().cloned());
    let host_arg_count = args.len();
    for task in selection
        .split(',')
        .map(str::trim)
        .filter(|task| !task.is_empty())
    {
        args.extend(["--task".into(), task.into()]);
    }
    if !selection.is_empty() && args.len() == host_arg_count {
        args.extend(["--task".into(), String::new()]);
    }
    if apply {
        args.push("--apply".into());
    }
    args
}

async fn backend(
    project: String,
    entries: [String; 2],
    args: Vec<String>,
) -> Result<Value, String> {
    backend_with_cancel(project, entries, args, None).await
}

async fn backend_with_cancel(
    project: String,
    entries: [String; 2],
    args: Vec<String>,
    cancel: Option<oneshot::Receiver<()>>,
) -> Result<Value, String> {
    let root = repository_root(&PathBuf::from(&project), &entries)?;
    if crate::ai_worker::handles(&args) {
        return crate::ai_worker::request(root, entries, args, cancel).await;
    }
    let deployment = args.first().is_some_and(|arg| arg == "run");
    let mut command = crate::ai_worker::backend_command();
    command
        .env("PYINFRA_MANAGER_PROJECT", &root)
        .env(
            "PYINFRA_MANAGER_VAULT_SOURCE",
            include_str!("../backend/vault.py"),
        )
        .env("PYINFRA_MANAGER_INVENTORY", &entries[0])
        .env("PYINFRA_MANAGER_DEPLOYMENT", &entries[1])
        .args(args)
        .current_dir(root);
    let (output, cancellation_failed) = run_command(command, cancel, deployment).await?;
    let parsed = serde_json::from_slice::<Value>(&output.stdout);
    let mut value = if !output.status.success() {
        // A failed deployment still has a structured result and raw local output.
        // Validation/backend failures remain errors rather than successful runs.
        if let Ok(value) = parsed
            && value["returncode"].as_i64().is_some()
            && value["stdout"].is_string()
        {
            value
        } else {
            let stderr = String::from_utf8_lossy(&output.stderr);
            let message = serde_json::from_str::<Value>(&stderr)
                .ok()
                .and_then(|value| value["error"].as_str().map(str::to_owned));
            return Err(message.unwrap_or_else(|| stderr.into_owned()));
        }
    } else {
        parsed.map_err(|error| format!("Invalid backend response: {error}"))?
    };
    if cancellation_failed && value.is_object() {
        value["cancellation_warning"] = Value::String(
            "Cancellation could not be confirmed; the local process has exited.".into(),
        );
    }
    Ok(value)
}

async fn run_command(
    mut command: Command,
    cancel: Option<oneshot::Receiver<()>>,
    deployment: bool,
) -> Result<(Output, bool), String> {
    command
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());
    // Each cancellable invocation owns a local process group. Only that group
    // receives a signal, and the backend is reaped before reporting completion.
    if cancel.is_some() {
        command.process_group(0);
    }
    let child = command.spawn().map_err(|error| error.to_string())?;
    let pid = child.id();
    let mut wait = Box::pin(child.wait_with_output());
    let mut cancellation_failed = false;
    let output = if let Some(mut request) = cancel {
        tokio::select! {
            biased;
            result = &mut wait => result,
            result = &mut request => {
                if result.is_ok() {
                    let pid = pid.ok_or("Backend process ID unavailable")?;
                    let target = format!("-{pid}");
                    // Request a graceful interrupt for deployments. Inference is
                    // read-only and can be stopped immediately.
                    let signal = if deployment { "-INT" } else { "-KILL" };
                    let signalled = Command::new("/bin/kill")
                        .args([signal, "--", target.as_str()])
                        .output()
                        .await
                        .is_ok_and(|result| result.status.success());
                    let output = wait.await.map_err(|error| error.to_string())?;
                    if signalled && !output.status.success() {
                        return Err(if deployment {
                            "Local deployment interrupted. Target operations may continue; applied changes are not rolled back."
                        } else {
                            "Local AI operation cancelled."
                        }.into());
                    }
                    cancellation_failed = !signalled;
                    Ok(output)
                } else {
                    wait.await
                }
            }
        }
    } else {
        wait.await
    }
    .map_err(|error| error.to_string())?;
    Ok((output, cancellation_failed))
}

fn model_label(status: &str) -> &'static str {
    match status {
        "ready" => "Local AI model available",
        "disabled" => "Local AI disabled (optional)",
        "unavailable" => "Configured local AI model or llama.cpp server unavailable",
        _ => "Local AI availability unknown",
    }
}

fn advice_result(value: &Value) -> String {
    let status = value["status"].as_str().unwrap_or("unknown");
    let description = value["description"].as_str().unwrap_or("");
    let warning = value["cancellation_warning"].as_str().unwrap_or("");
    if description.is_empty() {
        format!("Local AI: {status}. {warning}").trim().to_owned()
    } else {
        format!("AI suggestion ({status}): {description} {warning}")
            .trim()
            .to_owned()
    }
}

fn save_feedback(
    value: &Value,
    changed: &'static str,
    unchanged: &'static str,
) -> Result<&'static str, &'static str> {
    match value["changed"].as_bool() {
        Some(true) => Ok(changed),
        Some(false) => Ok(unchanged),
        None => Err("Missing save change status; reload before retrying."),
    }
}

fn configuration_drift_summary(value: &Value) -> String {
    let mut lines = vec!["Local configuration drift (selected literal settings only)".to_owned()];
    if let Some(rows) = value["rows"].as_array() {
        for row in rows {
            if let (Some(setting), Some(status)) = (row["setting"].as_str(), row["status"].as_str())
            {
                lines.push(format!("{setting}: {status}"));
            }
        }
    } else {
        lines.push("Drift report unavailable.".into());
    }
    lines.join("\n")
}

fn deployment_result(value: &Value) -> Result<String, String> {
    let returncode = value["returncode"]
        .as_i64()
        .ok_or("Missing deployment exit status")?;
    let status = match (value["analysis"]["mode"].as_str(), returncode == 0) {
        (Some("preview"), true) => "Preview completed",
        (Some("preview"), false) => "Preview failed",
        (_, true) => "Deployment completed",
        (_, false) => "Deployment failed",
    };
    Ok(format!(
        "{status} (exit {returncode})\n{}\n{}\nAdvisory analysis: {}\n{}",
        value["stdout"].as_str().unwrap_or(""),
        value["stderr"].as_str().unwrap_or(""),
        value["analysis"],
        value["cancellation_warning"].as_str().unwrap_or("")
    ))
}

async fn load_page(
    project: String,
    entries: [String; 2],
    page: Page,
) -> Result<Vec<Value>, String> {
    let mut values = Vec::new();
    for command in page.commands() {
        let result = backend(project.clone(), entries.clone(), vec![(*command).into()]).await;
        if *command == "description-quality" {
            // The description backend can be upgraded independently. Keep the
            // other diagnostics visible and explicitly report an unavailable report.
            values.push(result.unwrap_or_else(|_| {
                serde_json::json!({"error": "Description quality report unavailable. Check the installed Manager backend."})
            }));
        } else {
            values.push(result?);
        }
    }
    Ok(values)
}

fn analysis_paths(analysis: &Value, section: &str, key: &str) -> Vec<String> {
    analysis[section][key]
        .as_array()
        .into_iter()
        .flatten()
        .filter_map(|path| path.as_str().map(str::to_owned))
        .collect()
}

fn analysis_summary(analysis: &Value) -> String {
    let mut lines = Vec::new();
    for (section, heading) in [
        ("declared_tasks", "Project-declared selectable tasks"),
        ("includes", "Literal includes"),
        ("references", "Observed configuration references"),
        ("inferred_references", "Inferred alias references"),
        ("warnings", "Unresolved constructs"),
    ] {
        if let Some(entries) = analysis[section].as_object() {
            lines.push(heading.to_owned());
            for key in entries.keys() {
                let paths = analysis_paths(analysis, section, key);
                if !paths.is_empty() {
                    lines.push(format!("  {key}: {}", paths.join(", ")));
                }
            }
        }
    }
    lines.join("\n")
}

fn task_path(task: &Value) -> &str {
    task["path"].as_str().unwrap_or("")
}

fn task_label(task: &Value) -> String {
    format!(
        "{} · {}",
        task["group"].as_str().unwrap_or("Other"),
        task["name"].as_str().unwrap_or("Unnamed task")
    )
}

fn task_options<'a>(catalog: &'a [Value], search: &str) -> Vec<&'a Value> {
    let query = search.to_lowercase();
    catalog
        .iter()
        .filter(|task| {
            !task_path(task).is_empty()
                && (task_label(task).to_lowercase().contains(&query)
                    || task["description"]
                        .as_str()
                        .unwrap_or("")
                        .to_lowercase()
                        .contains(&query))
        })
        .collect()
}

async fn open_settings(
    project: String,
    entries: [String; 2],
    key: String,
    relative: String,
) -> Result<String, String> {
    let root = repository_root(&PathBuf::from(&project), &entries)?;
    backend(
        project.clone(),
        entries.clone(),
        vec!["init-config".into(), "--key".into(), key.clone()],
    )
    .await?;
    backend(project, entries, vec!["backup-config".into(), key]).await?;
    Command::new("xdg-open")
        .arg(root.join(relative))
        .spawn()
        .map_err(|error| error.to_string())?;
    Ok("Opened configuration; private backup created.".into())
}

impl AppModel {
    fn scroll_to_top(&self) -> Task<cosmic::Action<Message>> {
        cosmic::iced::widget::scrollable::snap_to(
            self.body_scroll.clone(),
            cosmic::iced::widget::scrollable::RelativeOffset {
                x: None,
                y: Some(0.0),
            },
        )
    }

    fn reload(&mut self) -> Task<cosmic::Action<Message>> {
        self.generation += 1;
        let generation = self.generation;
        let page = self.page;
        self.loading = true;
        Task::perform(
            load_page(self.checkout.clone(), self.active_entries.clone(), page),
            move |result| Message::Loaded(generation, page, result),
        )
        .map(cosmic::Action::App)
    }

    fn ai_setup_action(&mut self, kind: u8, args: Vec<String>) -> Task<cosmic::Action<Message>> {
        let label = if kind == 3 {
            "Downloading local AI model…"
        } else {
            "Checking local AI setup…"
        };
        let cancel = self.begin_operation(label, kind == 1 || kind == 3);
        let project = self.checkout.clone();
        let entries = self.active_entries.clone();
        Task::perform(
            backend_with_cancel(project, entries, args, cancel),
            move |result| Message::AiSetupFinished(kind, result),
        )
        .map(cosmic::Action::App)
    }

    fn begin_operation(&mut self, label: &str, cancellable: bool) -> Option<oneshot::Receiver<()>> {
        self.running = true;
        self.feedback.set(self.page, String::new());
        self.running_label = label.into();
        if cancellable {
            let (sender, receiver) = oneshot::channel();
            self.cancel_operation = Some(sender);
            Some(receiver)
        } else {
            self.cancel_operation = None;
            None
        }
    }

    fn finish_operation(&mut self) {
        self.running = false;
        self.running_label.clear();
        self.cancel_operation = None;
    }

    fn vault_timer(epoch: u64) -> Task<cosmic::Action<Message>> {
        Task::perform(
            async {
                tokio::time::sleep(std::time::Duration::from_secs(5)).await;
            },
            move |_| Message::VaultTick(epoch),
        )
        .map(cosmic::Action::App)
    }

    fn execute(&mut self, page: Page, args: Vec<String>) -> Task<cosmic::Action<Message>> {
        let inference = args
            .first()
            .is_some_and(|arg| arg == "generate-description");
        let cancel = self.begin_operation(
            if inference {
                "Generating missing local AI descriptions…"
            } else {
                "Working…"
            },
            inference,
        );
        self.feedback.set(page, String::new());
        let project = self.checkout.clone();
        let entries = self.active_entries.clone();
        Task::perform(
            async move {
                let value = backend_with_cancel(project, entries, args, cancel).await?;
                if value["description_catalog"].as_bool() == Some(true) {
                    let status = value["status"].as_str().unwrap_or("unknown");
                    let detail = value["detail"].as_str().unwrap_or("");
                    let summary = format!(
                        "Description analysis: {status}. {} generated, {} cached, {} missing, {} skipped.",
                        value["generated"].as_u64().unwrap_or(0),
                        value["cached"].as_u64().unwrap_or(0),
                        value["failed"].as_u64().unwrap_or(0),
                        value["skipped"].as_u64().unwrap_or(0),
                    );
                    Ok(format!("{summary} {detail}").trim().to_owned())
                } else if value["configuration_drift"].as_bool() == Some(true) {
                    Ok(configuration_drift_summary(&value))
                } else if let Some(changed) = value["changed"].as_bool() {
                    Ok(if changed {
                        "Settings saved."
                    } else {
                        "No changes needed."
                    }
                    .into())
                } else if value["valid"].as_bool() == Some(true) {
                    Ok("Configuration syntax is valid.".into())
                } else if value["launched"].as_bool() == Some(true) {
                    Ok("Vault editor opened in a separate terminal.".into())
                } else {
                    Ok("Completed.".into())
                }
            },
            move |result| Message::Finished(page, result),
        )
        .map(cosmic::Action::App)
    }

    fn execute_advice(&mut self, page: Page, args: Vec<String>) -> Task<cosmic::Action<Message>> {
        let cancel = self.begin_operation("Generating local AI analysis…", true);
        Task::perform(
            backend_with_cancel(
                self.checkout.clone(),
                self.active_entries.clone(),
                args,
                cancel,
            ),
            move |result| Message::AdviceFinished(page, result),
        )
        .map(cosmic::Action::App)
    }

    fn execute_deployment(&mut self, args: Vec<String>) -> Task<cosmic::Action<Message>> {
        self.show_deployment_results = true;
        let cancel = self.begin_operation(
            "Running deployment… Cancellation stops local execution only; target changes may continue.",
            true,
        );
        self.feedback.set(Page::Deploy, String::new());
        self.deployment_output.clear();
        self.deployment_advice.clear();
        self.last_deployment_analysis = Value::Null;
        let operation = Task::perform(
            backend_with_cancel(
                self.checkout.clone(),
                self.active_entries.clone(),
                args,
                cancel,
            ),
            Message::DeploymentFinished,
        )
        .map(cosmic::Action::App);
        Task::batch([operation, self.scroll_to_top()])
    }

    fn task_controls(&self) -> Element<'_, Message> {
        let spacing = cosmic::theme::spacing();
        let label = if self.picker_open {
            "Hide task selection".to_owned()
        } else {
            "Choose individual tasks…".to_owned()
        };
        let trigger = widget::button::standard(label)
            .on_press_maybe((!self.loading && !self.running).then_some(Message::ToggleTaskPicker));
        let mut section = widget::column::with_capacity(self.selected.len() + 4)
            .push(widget::text::heading("Tasks"))
            .push(widget::text(if self.all_tasks {
                "All configured tasks".to_owned()
            } else {
                format!("{} individually selected tasks", self.selected.len())
            }))
            .push(
                widget::flex_row(vec![
                    widget::button::standard("Use all configured tasks")
                        .on_press_maybe(
                            (!self.all_tasks && !self.running && !self.loading)
                                .then_some(Message::SelectAllTasks),
                        )
                        .into(),
                    trigger.into(),
                ])
                .spacing(spacing.space_s),
            )
            .spacing(spacing.space_s);
        if self.picker_open {
            let options = task_options(&self.catalog, &self.search);
            let mut list =
                widget::column::with_capacity(options.len() * 2 + 5).spacing(spacing.space_s);
            if self.all_tasks {
                list = list.push(widget::text::caption(
                    "Selecting an individual task switches to partial deployment.",
                ));
            }
            let mut groups: Vec<_> = options
                .iter()
                .filter_map(|task| task["group"].as_str())
                .collect();
            groups.sort_unstable();
            groups.dedup();
            for group in groups {
                let items: Vec<_> = options
                    .iter()
                    .filter(|task| task["group"].as_str() == Some(group))
                    .collect();
                if items.is_empty() {
                    continue;
                }
                list = list.push(widget::text::heading(group));
                for task in items {
                    let path = task_path(task);
                    let selected = self.selected.iter().any(|item| item == path);
                    let selectable = task["selectable"].as_bool() == Some(true);
                    let name = task["name"].as_str().unwrap_or("Unnamed task");
                    let description = task["description"].as_str().unwrap_or("");
                    let label = if !selectable {
                        format!("{name} (not independently deployable)")
                    } else if selected {
                        format!("{name} (selected)")
                    } else {
                        name.to_owned()
                    };
                    if selectable {
                        let path = path.to_owned();
                        list = list.push(
                            widget::checkbox(selected)
                                .label(name)
                                .on_toggle(move |_| Message::TaskSelected(path.clone())),
                        );
                    } else {
                        list = list.push(widget::text::caption(label));
                    }
                    if !description.is_empty() {
                        list = list.push(widget::text::caption(description));
                    }
                    let dependencies = analysis_paths(&self.project_analysis, "includes", path);
                    if !dependencies.is_empty() {
                        list = list.push(widget::text::caption(format!(
                            "Literal includes: {}",
                            dependencies.join(", ")
                        )));
                    }
                }
            }
            if options.is_empty() {
                list = list.push(widget::text("No matching tasks"));
            }
            section = section
                .push(
                    widget::text_input("Search tasks", &self.search).on_input(Message::SearchTasks),
                )
                .push(list)
                .push(widget::button::suggested("Done").on_press(Message::CloseTaskPicker));
        }
        if !self
            .catalog
            .iter()
            .any(|task| task["selectable"].as_bool() == Some(true))
        {
            section = section.push(widget::text::caption(
                "This project supports full deployment only. Discovered includes are informational.",
            ));
        }
        for path in self.selected.iter().take(6) {
            if let Some(task) = self.catalog.iter().find(|task| task_path(task) == path) {
                section = section.push(
                    widget::row::with_capacity(2)
                        .push(widget::text(task_label(task)))
                        .push(
                            widget::button::text("Remove")
                                .on_press(Message::RemoveTask(path.clone())),
                        )
                        .spacing(spacing.space_s),
                );
            }
        }
        if self.selected.len() > 6 {
            section = section.push(widget::text::caption(format!(
                "And {} more. Open task selection to review or remove them.",
                self.selected.len() - 6
            )));
        }
        section.into()
    }

    fn current_list(&self, id: &str) -> Vec<String> {
        self.settings
            .iter()
            .find(|setting| setting["id"].as_str() == Some(id))
            .map(|setting| {
                let raw = self
                    .setting_edits
                    .get(id)
                    .cloned()
                    .unwrap_or_else(|| setting_text(setting));
                if setting["kind"] == "mapping" {
                    mapping_items(&raw)
                } else {
                    list_items(&raw)
                }
            })
            .unwrap_or_default()
    }

    fn set_list(&mut self, id: String, items: Vec<String>) -> bool {
        if let Some(setting) = self.settings.iter().find(|setting| {
            setting["id"].as_str() == Some(&id)
                && setting["editable"].as_bool() == Some(true)
                && matches!(setting["kind"].as_str(), Some("list" | "mapping"))
        }) {
            let value = if setting["kind"] == "mapping" {
                let Some(value) = mapping_value(&items) else {
                    return false;
                };
                value
            } else {
                serde_json::json!(items)
            };
            if value == setting["value"] {
                self.setting_edits.remove(&id);
            } else {
                self.setting_edits.insert(id, value.to_string());
            }
            true
        } else {
            false
        }
    }

    fn list_control<'a>(&'a self, setting: &'a Value) -> Element<'a, Message> {
        let id = setting["id"].as_str().unwrap_or("");
        let label = setting["label"].as_str().unwrap_or("");
        let spacing = cosmic::theme::spacing();
        let items = self.current_list(id);
        let mapping = setting["kind"] == "mapping";
        let expanded = list_expanded(items.len(), self.lists_open.iter().any(|key| key == id));
        let description = setting["description"].as_str().unwrap_or("");
        let mut body = widget::column::with_capacity(5)
            .push(widget::text::heading(label))
            .spacing(spacing.space_s);
        if !description.is_empty() {
            body = body.push(widget::text::caption(description));
        }
        if mapping {
            if self.json_inputs.contains_key(id) {
                return body.push(self.json_control(setting)).into();
            }
            body = body.push(widget::button::standard("Edit as JSON").on_press_maybe(
                (!self.running && !self.loading).then(|| Message::ToggleJsonEditor(id.into())),
            ));
        }
        if items.len() > COLLAPSED_LIST_LIMIT {
            body = body.push(
                widget::button::standard(format!(
                    "{} {} entries",
                    if expanded { "Hide" } else { "Show" },
                    items.len()
                ))
                .on_press(Message::ToggleList(id.into())),
            );
        }
        if !expanded {
            return body.into();
        }
        let mut chips: Vec<Element<'_, Message>> = Vec::new();
        for (index, item) in items.into_iter().enumerate() {
            chips.push(
                widget::row::with_capacity(2)
                    .push(
                        widget::button::standard(item)
                            .on_press(Message::EditListItem(id.into(), index)),
                    )
                    .push(
                        widget::button::standard("×")
                            .on_press(Message::RemoveListItem(id.into(), index)),
                    )
                    .into(),
            );
        }
        body = body.push(widget::flex_row(chips).spacing(spacing.space_s));
        if let Some(content) = self.list_inputs.get(id) {
            let name = id.to_owned();
            let editing = self.list_editing.contains_key(id);
            body = body
                .push(
                    widget::TextEditor::new(content)
                        .placeholder(if mapping {
                            "key = JSON value (one per line)"
                        } else {
                            "One entry per line"
                        })
                        .height(Length::Fixed(76.0))
                        .on_action(move |action| Message::ListInput(name.clone(), action)),
                )
                .push(
                    widget::row::with_capacity(2)
                        .push(
                            widget::button::standard(if editing { "Update" } else { "+ Add" })
                                .on_press(Message::AddListItems(id.into())),
                        )
                        .push(
                            widget::button::standard("Cancel")
                                .on_press(Message::CancelListEdit(id.into())),
                        )
                        .spacing(spacing.space_s),
                );
        }
        body.push(widget::text::caption(if mapping {
            "Click to edit; × removes. Use key = JSON value, e.g. vm.swappiness = 10."
        } else {
            "Click an entry to edit; × removes it. Paste one entry per line."
        }))
        .into()
    }

    fn json_control<'a>(&'a self, setting: &'a Value) -> Element<'a, Message> {
        let id = setting["id"].as_str().unwrap_or("");
        let busy = self.running || self.loading;
        let spacing = cosmic::theme::spacing();
        let mut body = widget::column::with_capacity(3)
            .spacing(spacing.space_s)
            .width(Length::Fill);
        if let Some(content) = self.json_inputs.get(id) {
            let name = id.to_owned();
            body = body
                .push(
                    widget::TextEditor::new(content)
                        .height(Length::Fixed(240.0))
                        .on_action(move |action| Message::JsonInput(name.clone(), action)),
                )
                .push(widget::text::caption(
                    "Stage or cancel JSON edits before saving settings.",
                ))
                .push(
                    widget::row::with_capacity(2)
                        .push(
                            widget::button::suggested("Stage JSON")
                                .on_press_maybe((!busy).then(|| Message::StageJson(id.into()))),
                        )
                        .push(
                            widget::button::standard("Cancel").on_press_maybe(
                                (!busy).then(|| Message::ToggleJsonEditor(id.into())),
                            ),
                        )
                        .spacing(spacing.space_s),
                );
        } else {
            body = body.push(
                widget::button::standard("Edit JSON")
                    .on_press_maybe((!busy).then(|| Message::ToggleJsonEditor(id.into()))),
            );
        }
        body.into()
    }

    fn setting_control<'a>(&'a self, setting: &'a Value) -> Element<'a, Message> {
        let id = setting["id"].as_str().unwrap_or("");
        let label = setting["label"].as_str().unwrap_or("");
        let description = setting["description"].as_str().unwrap_or("");
        let kind = setting["kind"].as_str().unwrap_or("");
        let value = self
            .setting_edits
            .get(id)
            .cloned()
            .unwrap_or_else(|| setting_text(setting));
        if setting["editable"].as_bool() == Some(true) {
            if matches!(kind, "list" | "mapping") {
                return self.list_control(setting);
            }
            if kind == "json" {
                return widget::column::with_capacity(3)
                    .push(widget::text::heading(label))
                    .push(widget::text::caption(description))
                    .push(self.json_control(setting))
                    .width(Length::Fill)
                    .into();
            }
        }
        let input: Element<'_, Message> = if setting["editable"].as_bool() != Some(true) {
            widget::text("Read-only · use external editor").into()
        } else if kind == "boolean" {
            let name = id.to_owned();
            let choices = vec!["Unset", "Disabled", "Enabled"];
            let selected = match value.as_str() {
                "false" => 1,
                "true" => 2,
                _ => 0,
            };
            widget::dropdown(choices, Some(selected), move |index| {
                Message::SettingChanged(name.clone(), ["", "false", "true"][index].into())
            })
            .into()
        } else if kind == "choice" {
            let name = id.to_owned();
            let mut choices = Vec::new();
            if setting["default"].is_null() {
                choices.push(String::new());
            }
            choices.extend(
                setting["choices"]
                    .as_array()
                    .into_iter()
                    .flatten()
                    .filter_map(|item| item.as_str().map(str::to_owned)),
            );
            let selected = choices.iter().position(|item| item == &value);
            let options = choices.clone();
            widget::dropdown(choices, selected, move |index| {
                Message::SettingChanged(name.clone(), options[index].clone())
            })
            .into()
        } else {
            let name = id.to_owned();
            widget::text_input("", value)
                .on_input(move |value| Message::SettingChanged(name.clone(), value))
                .width(Length::Fill)
                .into()
        };
        let description = if setting["present"].as_bool() == Some(false) {
            format!("{description} (not explicitly configured)")
                .trim()
                .to_owned()
        } else {
            description.to_owned()
        };
        if setting["editable"].as_bool() == Some(true)
            && matches!(kind, "text" | "integer" | "number")
        {
            let mut column = widget::column::with_capacity(3)
                .push(widget::text::heading(label))
                .spacing(cosmic::theme::spacing().space_s)
                .width(Length::Fill);
            if !description.is_empty() {
                column = column.push(widget::text::caption(description));
            }
            return column.push(input).into();
        }
        let mut item = widget::settings::item::builder(label);
        if !description.is_empty() {
            item = item.description(description);
        }
        item.flex_control(widget::container(input).width(Length::Fixed(240.0)))
            .into()
    }

    fn matching_hosts(&self) -> Vec<&String> {
        let query = self.host_search.trim().to_lowercase();
        let group_matches: std::collections::HashSet<_> = self
            .host_groups
            .iter()
            .filter(|(name, _)| name.to_lowercase().contains(&query))
            .flat_map(|(_, members)| members.iter())
            .collect();
        self.hosts
            .iter()
            .filter(|host| host.to_lowercase().contains(&query) || group_matches.contains(host))
            .collect()
    }

    fn host_controls(&self) -> Element<'_, Message> {
        let spacing = cosmic::theme::spacing();
        let mut section = widget::column::with_capacity(12)
            .push(widget::text::heading("Deployment targets"))
            .spacing(spacing.space_s);
        if self.hosts.is_empty() {
            section = section.push(widget::text("No enabled inventory hosts"));
            for warning in &self.host_warnings {
                section = section.push(widget::text::caption(warning));
            }
            return section.into();
        }
        let selected: std::collections::HashSet<_> = self.selected_hosts.iter().collect();
        section = section.push(widget::text(format!(
            "{} of {} enabled hosts selected",
            selected.len(),
            self.hosts.len()
        )));
        section = section.push(
            widget::button::standard(if self.review_targets {
                "Hide selected hosts"
            } else {
                "Review selected hosts"
            })
            .on_press(Message::ReviewTargets),
        );
        if self.review_targets {
            section = section.push(widget::text(if self.selected_hosts.is_empty() {
                "No hosts selected.".to_owned()
            } else {
                self.selected_hosts.join("\n")
            }));
        }
        section = section.push(
            widget::checkbox(selected.len() == self.hosts.len())
                .label("All enabled hosts")
                .on_toggle(Message::SelectAllHosts),
        );
        let mut groups: Vec<Element<'_, Message>> = Vec::new();
        for (name, members) in &self.host_groups {
            if members.is_empty() {
                continue;
            }
            let checked = members.iter().all(|host| selected.contains(host));
            let name = name.clone();
            groups.push(
                widget::checkbox(checked)
                    .label(format!("{} ({})", name, members.len()))
                    .on_toggle(move |checked| Message::SelectGroup(name.clone(), checked))
                    .into(),
            );
        }
        if !groups.is_empty() {
            section = section
                .push(widget::text::heading("Inventory groups"))
                .push(widget::flex_row(groups).spacing(spacing.space_s));
        }
        for warning in &self.host_warnings {
            section = section.push(widget::text::caption(warning));
        }
        section = section
            .push(widget::text::heading("Individual hosts"))
            .push(
                widget::text_input("Filter hostnames or groups…", &self.host_search)
                    .on_input(Message::SearchHosts),
            )
            .push(
                widget::flex_row(vec![
                    widget::button::standard("Select matching")
                        .on_press(Message::SelectMatchingHosts)
                        .into(),
                    widget::button::standard("Clear selection")
                        .on_press(Message::SelectAllHosts(false))
                        .into(),
                ])
                .spacing(spacing.space_s),
            );
        let matching = self.matching_hosts();
        const HOSTS_PER_PAGE: usize = 24;
        let pages = matching.len().div_ceil(HOSTS_PER_PAGE).max(1);
        let page = self.host_page.min(pages - 1);
        let mut cells: Vec<Element<'_, Message>> = Vec::new();
        for host in matching
            .iter()
            .skip(page * HOSTS_PER_PAGE)
            .take(HOSTS_PER_PAGE)
        {
            let name = (*host).clone();
            cells.push(
                widget::container(
                    widget::checkbox(selected.contains(host))
                        .label(host.as_str())
                        .on_toggle(move |checked| Message::HostSelected(name.clone(), checked)),
                )
                .width(Length::Fixed(200.0))
                .into(),
            );
        }
        if matching.is_empty() {
            section = section.push(widget::text("No matching hosts"));
        } else {
            section = section.push(widget::flex_row(cells).spacing(spacing.space_s));
        }
        if pages > 1 {
            section =
                section.push(
                    widget::row::with_capacity(3)
                        .push(widget::button::standard("Previous").on_press_maybe(
                            (page > 0).then_some(Message::HostPage(page.saturating_sub(1))),
                        ))
                        .push(widget::text(format!("Page {} of {}", page + 1, pages)))
                        .push(widget::button::standard("Next").on_press_maybe(
                            (page + 1 < pages).then_some(Message::HostPage(page + 1)),
                        ))
                        .spacing(spacing.space_s),
                );
        }
        section
            .push(widget::text::caption(format!(
                "{} matching hosts",
                matching.len()
            )))
            .into()
    }
}

impl cosmic::Application for AppModel {
    type Executor = cosmic::executor::Default;
    type Flags = ();
    type Message = Message;
    const APP_ID: &'static str = "org.pyinfra.Manager";

    fn core(&self) -> &cosmic::Core {
        &self.core
    }
    fn core_mut(&mut self) -> &mut cosmic::Core {
        &mut self.core
    }

    fn init(core: cosmic::Core, _flags: ()) -> (Self, Task<cosmic::Action<Message>>) {
        let (root, entries) = discover_project().unwrap_or_else(|| {
            (
                std::env::current_dir().unwrap_or_else(|_| PathBuf::from(".")),
                Default::default(),
            )
        });
        let checkout = root.display().to_string();
        let mut nav = nav_bar::Model::builder().build();
        for (page, label) in [
            (Page::Overview, "Overview"),
            (Page::Settings, "Settings"),
            (Page::Secrets, "Secrets"),
            (Page::Deploy, "Deploy"),
            (Page::Diagnostics, "Diagnostics"),
        ] {
            nav.insert().text(label).data(page);
        }
        nav.activate_position(0);
        let mut app = Self {
            core,
            nav,
            page: Page::Overview,
            body_scroll: widget::Id::unique(),
            project_path: checkout.clone(),
            entry_paths: entries.clone(),
            active_entries: entries,
            checkout,
            generation: 0,
            loading: false,
            running: false,
            running_label: String::new(),
            cancel_operation: None,
            feedback: PageFeedback::default(),
            confirm_apply: false,
            hosts: Vec::new(),
            selected_hosts: Vec::new(),
            host_groups: Default::default(),
            host_warnings: Vec::new(),
            host_search: String::new(),
            show_deployment_results: false,
            review_targets: false,
            host_page: 0,
            hosts_initialized: false,
            catalog: Vec::new(),
            selected: Vec::new(),
            all_tasks: true,
            search: String::new(),
            picker_open: false,
            settings: Vec::new(),
            config_files: Value::Null,
            setting_edits: Default::default(),
            list_inputs: Default::default(),
            list_editing: Default::default(),
            json_inputs: Default::default(),
            settings_search: String::new(),
            settings_open: Vec::new(),
            lists_open: Vec::new(),
            advanced_settings_open: false,
            show_setting_references: false,
            overview: Value::Null,
            project_analysis: Value::Null,
            description_quality: Value::Null,
            quality_details_open: false,
            description_details_open: Vec::new(),
            model_status: String::new(),
            ai_setup_step: None,
            ai_setup_model: String::new(),
            ai_setup_models: Vec::new(),
            ai_setup_engine: false,
            ai_setup_override: false,
            ai_setup_tested: false,
            ai_setup_download_ready: false,
            ai_setup_resources: String::new(),
            ai_setup_feedback: String::new(),
            project_advice: String::new(),
            deployment_advice: String::new(),
            deployment_output: String::new(),
            last_deployment_analysis: Value::Null,
            vault: Value::Null,
            vault_session: VaultSession::default(),
            vault_editor: Default::default(),
            vault_discard: None,
        };
        let task = app.reload();
        (app, task)
    }

    fn nav_model(&self) -> Option<&nav_bar::Model> {
        Some(&self.nav)
    }

    fn on_nav_select(&mut self, id: nav_bar::Id) -> Task<cosmic::Action<Message>> {
        self.nav.activate(id);
        if let Some(page) = self.nav.active_data::<Page>().copied() {
            if page != Page::Secrets && self.vault_session.mode == CacheMode::Never {
                if self.vault_session.has_unsaved() {
                    self.feedback.set(
                        Page::Secrets,
                        "Save or explicitly lock the vault before leaving in Never cache mode."
                            .into(),
                    );
                    return Task::none();
                }
                self.vault_session.lock();
                self.vault_editor = Default::default();
            }
            self.page = page;
            self.picker_open = false;
            self.search.clear();
            self.confirm_apply = false;
            return Task::batch([self.reload(), self.scroll_to_top()]);
        }
        Task::none()
    }

    fn view(&self) -> Element<'_, Message> {
        let spacing = cosmic::theme::spacing();
        let mut body = widget::column::with_capacity(12)
            .spacing(spacing.space_m)
            .width(Length::Fill);
        let busy = self.running || self.loading;
        match self.page {
            Page::Overview => {
                if self.ai_setup_step.is_none() {
                    body = body
                        .push(widget::text::heading("Project files"))
                        .push(
                            widget::text_input("Project directory", &self.project_path)
                                .on_input(Message::ProjectPathChanged),
                        )
                        .push(
                            widget::text_input("Inventory file (optional)", &self.entry_paths[0])
                                .on_input(Message::InventoryPathChanged),
                        )
                        .push(
                            widget::text_input("Deployment file (optional)", &self.entry_paths[1])
                                .on_input(Message::DeploymentPathChanged),
                        )
                        .push(
                            widget::button::suggested("Open project")
                                .on_press_maybe((!self.running).then_some(Message::OpenCheckout)),
                        );
                    if let Some(hosts) = self.overview["hosts"].as_array() {
                        body = body
                            .push(widget::text::heading("Infrastructure"))
                            .push(widget::text(format!(
                                "{} enabled inventory hosts · {} task modules",
                                hosts.len(),
                                self.overview["tasks"]
                            )))
                            .push(widget::text(format!(
                                "{} configuration files",
                                self.overview["config_files"]
                            )));
                    }
                    body = body
                        .push(widget::text::heading("Optional local AI analysis"))
                        .push(widget::text(model_label(&self.model_status)))
                        .push(
                            widget::flex_row(vec![
                                widget::button::standard("AI setup wizard")
                                    .on_press_maybe((!busy).then_some(Message::AiSetupOpen))
                                    .into(),
                                widget::button::standard("Refresh model status")
                                    .on_press_maybe((!busy).then_some(Message::RefreshModelStatus))
                                    .into(),
                            ])
                            .spacing(spacing.space_s),
                        );
                }
                if let Some(step) = self.ai_setup_step {
                    let mut wizard = widget::column::with_capacity(8).spacing(spacing.space_s);
                    wizard = wizard.push(widget::text::heading(format!(
                        "AI setup — step {} of 3",
                        step + 1
                    )));
                    if self.ai_setup_override {
                        wizard = wizard.push(widget::text("PYINFRA_MANAGER_MODEL overrides preferences. Remove it and restart to save or disable AI here."));
                    }
                    match step {
                        0 => {
                            wizard = wizard.push(widget::text(if self.ai_setup_engine {
                                "llama-server or llama server found on PATH."
                            } else {
                                "Install a recent llama.cpp server (llama-server or llama) on PATH, then check again."
                            }));
                            wizard = wizard.push(widget::text("Use a trusted distribution package or official release: https://github.com/ggml-org/llama.cpp/releases"));
                            wizard = wizard.push(
                                widget::button::standard("Check engine again")
                                    .on_press_maybe((!busy).then_some(Message::AiSetupOpen)),
                            );
                        }
                        1 => {
                            wizard = wizard.push(widget::text("Choose a local instruction-tuned GGUF model. Start with a small 1–3B Q4 model; obtain it from a trusted publisher."));
                            wizard = wizard.push(widget::text(&self.ai_setup_resources));
                            wizard = wizard.push(widget::text::caption(
                                "Recommended: Qwen2.5 1.5B Instruct Q4_K_M (~1 GB, Hugging Face).",
                            ));
                            wizard = wizard.push(
                                widget::button::standard("Download recommended model")
                                    .on_press_maybe(
                                        (!busy && self.ai_setup_download_ready)
                                            .then_some(Message::AiSetupDownload),
                                    ),
                            );
                            for model in &self.ai_setup_models {
                                if let Some(path) = model["path"].as_str() {
                                    let size = model["size"].as_u64().unwrap_or(0) as f64
                                        / 1024.0
                                        / 1024.0;
                                    wizard = wizard.push(widget::text(format!(
                                        "{} ({size:.0} MiB)",
                                        model["name"].as_str().unwrap_or(path)
                                    )));
                                    wizard = wizard.push(
                                        widget::button::standard(if self.ai_setup_model == path {
                                            "Selected model"
                                        } else {
                                            "Use this model"
                                        })
                                        .on_press_maybe(
                                            (!busy).then_some(Message::AiSetupModel(path.into())),
                                        ),
                                    );
                                }
                            }
                            wizard = wizard.push(
                                widget::text_input(
                                    "Or enter an existing GGUF path",
                                    &self.ai_setup_model,
                                )
                                .on_input(Message::AiSetupModel),
                            );
                        }
                        _ => {
                            wizard = wizard.push(widget::text("Run a synthetic local inference test before enabling AI. No project data or secrets are used."));
                            wizard = wizard.push(
                                widget::button::standard("Test model").on_press_maybe(
                                    (!busy && !self.ai_setup_model.trim().is_empty())
                                        .then_some(Message::AiSetupTest),
                                ),
                            );
                            wizard = wizard.push(
                                widget::button::suggested("Enable local AI").on_press_maybe(
                                    (!busy && self.ai_setup_tested && !self.ai_setup_override)
                                        .then_some(Message::AiSetupSave),
                                ),
                            );
                        }
                    }
                    body = body.push(widget::settings::section().add(wizard));
                }
            }
            Page::Diagnostics => {
                body = body
                    .push(
                        widget::button::standard("Refresh diagnostics")
                            .on_press_maybe((!busy).then_some(Message::RefreshModelStatus)),
                    )
                    .push(
                        widget::button::standard("Validate configuration")
                            .on_press_maybe((!busy).then_some(Message::ValidateSettings)),
                    );
                body = body
                    .push(widget::text(
                        "Compare supported local inventory declarations without deploying.",
                    ))
                    .push(
                        widget::button::standard("Check local configuration drift")
                            .on_press_maybe((!busy).then_some(Message::CheckConfigurationDrift)),
                    );
                body = body
                    .push(widget::text::heading("Optional local AI analysis"))
                    .push(widget::text(model_label(&self.model_status)))
                    .push(
                        widget::button::standard("Analyze project with local AI").on_press_maybe(
                            (!busy && self.model_status == "ready")
                                .then_some(Message::GenerateProjectAdvice(false)),
                        ),
                    )
                    .push(
                        widget::button::standard("Refresh AI analysis").on_press_maybe(
                            (!busy && self.model_status == "ready")
                                .then_some(Message::GenerateProjectAdvice(true)),
                        ),
                    );
                if !self.project_advice.is_empty() {
                    body = body.push(widget::text(&self.project_advice));
                }
                body = body.push(
                    widget::settings::section()
                        .add(widget::text::heading("Description quality"))
                        .add(widget::text(description_quality_summary(
                            &self.description_quality,
                        )))
                        .add(
                            widget::button::standard(if self.quality_details_open {
                                "Hide missing entries and conflicts"
                            } else {
                                "Show missing entries and conflicts"
                            })
                            .on_press(Message::ToggleDescriptionQuality),
                        ),
                );
                if self.quality_details_open {
                    body = body.push(
                        widget::scrollable(widget::text(description_quality_details(
                            &self.description_quality,
                        )))
                        .height(Length::Fixed(220.0)),
                    );
                }
                if !self.project_analysis.is_null() {
                    body = body
                        .push(widget::text::heading("Static project analysis"))
                        .push(widget::text(
                            "Observed syntax and inferred aliases are advisory, not runtime dependencies.",
                        ))
                        .push(
                            widget::scrollable(widget::text(analysis_summary(&self.project_analysis)))
                                .height(Length::Fixed(240.0)),
                        );
                }
            }
            Page::Deploy => {
                if self.show_deployment_results {
                    body = body.push(widget::text::heading("Deployment output"));
                    if self.deployment_output.is_empty() {
                        body = body.push(widget::text(if self.running {
                            "Waiting for the local deployment process to finish."
                        } else {
                            "No deployment result yet. Configure targets and preview changes."
                        }));
                    } else {
                        if self.last_deployment_analysis["successful"].as_bool() == Some(false) {
                            body = body.push(
                                widget::flex_row(vec![
                                    widget::button::standard("Explain failure with local AI")
                                        .on_press_maybe(
                                            (!busy && self.model_status == "ready")
                                                .then_some(Message::ExplainFailure(false)),
                                        )
                                        .into(),
                                    widget::button::standard("Refresh explanation")
                                        .on_press_maybe(
                                            (!busy && self.model_status == "ready")
                                                .then_some(Message::ExplainFailure(true)),
                                        )
                                        .into(),
                                ])
                                .spacing(spacing.space_s),
                            );
                        }
                        if !self.deployment_advice.is_empty() {
                            body = body.push(widget::text(&self.deployment_advice));
                        }
                        body = body.push(widget::text::monotext(&self.deployment_output));
                    }
                } else if self.confirm_apply {
                    body = body
                        .push(widget::text::heading("Review deployment before applying"))
                        .push(widget::text("Applying changes modifies the selected targets. Cancellation does not roll back changes."))
                        .push(widget::text::heading("Target hosts"))
                        .push(widget::text(self.selected_hosts.join("\n")))
                        .push(widget::text::heading("Tasks"))
                        .push(widget::text(if self.all_tasks {
                            "All configured tasks".into()
                        } else {
                            self.selected.join("\n")
                        }));
                } else {
                    body = body
                        .push(widget::settings::section().add(self.host_controls()))
                        .push(widget::settings::section().add(self.task_controls()));
                }
            }
            Page::Settings => {
                let searching = !self.settings_search.trim().is_empty();
                let scopes = matching_settings(&self.settings, &self.settings_search);
                if scopes.is_empty() {
                    body = body.push(widget::text("No matching settings"));
                }
                body = body.push(
                    widget::button::standard(if self.advanced_settings_open {
                        "▾ Advanced configuration"
                    } else {
                        "▸ Advanced configuration"
                    })
                    .width(Length::Fill)
                    .on_press(Message::ToggleAdvancedSettings),
                );
                if self.advanced_settings_open {
                    body = body.push(
                        widget::checkbox(self.show_setting_references)
                            .label("Show observed and inferred task references")
                            .on_toggle(|_| Message::ToggleSettingReferences),
                    );
                    if let Some(files) = self.config_files.as_object() {
                        for (key, entry) in files {
                            if let Some(relative) = entry[1].as_str() {
                                body = body.push(
                                    widget::button::standard(format!("Edit {relative}"))
                                        .on_press_maybe((!busy).then(|| {
                                            Message::OpenConfig(key.clone(), relative.into())
                                        })),
                                );
                            }
                        }
                    }
                    body = body.push(
                        widget::button::standard("Validate configuration")
                            .on_press_maybe((!busy).then_some(Message::ValidateSettings)),
                    );
                }
                for (scope, matches) in scopes {
                    let open = searching || self.settings_open.iter().any(|item| item == scope);
                    let pending = matches
                        .iter()
                        .filter(|setting| {
                            setting["id"]
                                .as_str()
                                .is_some_and(|id| self.setting_edits.contains_key(id))
                        })
                        .count();
                    let title = format!(
                        "{} {} ({} settings, {} changed)",
                        if open { "▾" } else { "▸" },
                        scope,
                        matches.len(),
                        pending
                    );
                    let mut section = if searching {
                        widget::settings::section().add(widget::text::heading(title))
                    } else {
                        widget::settings::section().add(
                            widget::button::standard(title)
                                .width(Length::Fill)
                                .on_press(Message::ToggleSettingsGroup(scope.into())),
                        )
                    };
                    if open {
                        for (group, settings) in settings_subgroups(&matches) {
                            let key = settings_subgroup_key(scope, group);
                            let expanded =
                                group.is_empty() || searching || self.settings_open.contains(&key);
                            let mut subsection = widget::column::with_capacity(settings.len() + 1)
                                .spacing(spacing.space_s);
                            if !group.is_empty() {
                                let pending = settings
                                    .iter()
                                    .filter(|setting| {
                                        setting["id"]
                                            .as_str()
                                            .is_some_and(|id| self.setting_edits.contains_key(id))
                                    })
                                    .count();
                                let title = format!(
                                    "{} {} ({} settings, {} changed)",
                                    if expanded { "▾" } else { "▸" },
                                    group,
                                    settings.len(),
                                    pending
                                );
                                subsection = if searching {
                                    subsection.push(widget::text::heading(title))
                                } else {
                                    subsection.push(
                                        widget::button::standard(title)
                                            .width(Length::Fill)
                                            .on_press(Message::ToggleSettingsGroup(key)),
                                    )
                                };
                            }
                            if expanded {
                                for setting in settings {
                                    let mut control = widget::column::with_capacity(3)
                                        .push(self.setting_control(setting));
                                    if self.show_setting_references {
                                        let path = setting["path"].as_str().unwrap_or("");
                                        let observed = analysis_paths(
                                            &self.project_analysis,
                                            "references",
                                            path,
                                        );
                                        let inferred = analysis_paths(
                                            &self.project_analysis,
                                            "inferred_references",
                                            path,
                                        );
                                        if !observed.is_empty() {
                                            control = control.push(widget::text::caption(format!(
                                                "Observed in: {}",
                                                observed.join(", ")
                                            )));
                                        }
                                        if !inferred.is_empty() {
                                            control = control.push(widget::text::caption(format!(
                                                "Inferred alias reference: {}",
                                                inferred.join(", ")
                                            )));
                                        }
                                    }
                                    if let (Some(id), Some(status)) = (
                                        setting["id"].as_str(),
                                        setting["description_status"].as_str(),
                                    ) {
                                        if status != "documented"
                                            && (self.show_setting_references
                                                || matches!(status, "cached" | "generated"))
                                        {
                                            let open = self
                                                .description_details_open
                                                .iter()
                                                .any(|key| key == id);
                                            control = control.push(
                                                widget::button::text(if open {
                                                    "Hide description details"
                                                } else {
                                                    "Description details"
                                                })
                                                .on_press(Message::ToggleDescriptionDetails(
                                                    id.into(),
                                                )),
                                            );
                                            if open {
                                                control = control.push(widget::text::caption(
                                                    description_status_label(status),
                                                ));
                                                for source in description_sources(
                                                    setting,
                                                    "description_sources",
                                                ) {
                                                    control = control.push(widget::text::caption(
                                                        format!("Source consulted: {source}"),
                                                    ));
                                                }
                                                for source in description_sources(
                                                    setting,
                                                    "description_conflicts",
                                                ) {
                                                    control = control.push(widget::text::caption(format!("Conflicting documented default: {source}")));
                                                }
                                                if let Some(failure) =
                                                    setting["description_last_failure"].as_str()
                                                {
                                                    control = control.push(widget::text::caption(
                                                        format!(
                                                            "Last attempt: {}",
                                                            description_status_label(failure)
                                                        ),
                                                    ));
                                                }
                                                if can_regenerate_description(setting) {
                                                    control = control.push(
                                                        widget::button::standard(
                                                            "Regenerate description",
                                                        )
                                                        .on_press_maybe(
                                                            (!busy && self.model_status == "ready")
                                                                .then(|| {
                                                                    Message::RegenerateDescription(
                                                                        id.into(),
                                                                    )
                                                                }),
                                                        ),
                                                    );
                                                }
                                            }
                                        }
                                    }
                                    subsection = subsection.push(control);
                                }
                            }
                            section = section.add(subsection);
                        }
                    }
                    body = body.push(section);
                }
            }
            Page::Secrets => {
                let supported = self.vault["supported"].as_bool() == Some(true);
                let exists = self.vault["encrypted"].as_bool() == Some(true);
                let safe = self.vault["plaintext"].as_bool() == Some(false);
                let session = &self.vault_session;
                if exists && safe {
                    body = body
                        .push(widget::dropdown(
                            vec!["Never cache", "Lock after inactivity", "Until exit"],
                            Some(session.mode.index()),
                            Message::VaultCache,
                        ))
                        .push(
                            widget::text_input("GPG passphrase", &session.password.0)
                                .password()
                                .on_input(|value| Message::VaultPassword(SecretText(value))),
                        );
                    if session.mode != CacheMode::Session {
                        body = body.push(widget::dropdown(
                            vec!["15 minutes", "5 minutes", "30 minutes", "60 minutes"],
                            Some(session.timeout_index),
                            Message::VaultTimeout,
                        ));
                    }
                    if session.document.is_some() {
                        body = body
                            .push(widget::text::caption(
                                "Unlocked: all secret values are visible.",
                            ))
                            .push(
                                widget::TextEditor::new(&self.vault_editor)
                                    .height(Length::Fixed(520.0))
                                    .on_action(|action| Message::VaultJson(Private(action))),
                            );
                    } else {
                        body = body.push(
                            widget::button::suggested("Unlock").on_press_maybe(
                                (!busy && !session.password.0.is_empty())
                                    .then_some(Message::VaultUnlock),
                            ),
                        );
                    }
                } else if !safe {
                    body = body.push(widget::text(
                        "Resolve plaintext or unsafe vault files first.",
                    ));
                }
                body = body
                    .push(widget::text::heading("External editor"))
                    .push(widget::text::caption(
                        "External editing does not use Manager's passphrase cache.",
                    ))
                    .push(widget::button::standard("Edit externally").on_press_maybe(
                        (!busy && supported && exists && safe).then_some(Message::VaultEdit),
                    ))
                    .push(
                        widget::button::standard("Create vault externally").on_press_maybe(
                            (!busy && supported && !exists && safe).then_some(Message::VaultCreate),
                        ),
                    );
            }
        }
        let mut header = widget::column::with_capacity(8)
            .spacing(spacing.space_s)
            .width(Length::Fill);
        header = header.push(widget::text::title2(match self.page {
            Page::Overview if self.ai_setup_step.is_some() => "AI setup",
            Page::Overview => "Overview",
            Page::Diagnostics => "Diagnostics",
            Page::Deploy => "Deploy",
            Page::Settings => "Settings",
            Page::Secrets => "Encrypted secrets",
        }));
        if self.running {
            let mut status: Vec<Element<'_, Message>> =
                vec![widget::text::caption(&self.running_label).into()];
            if self.cancel_operation.is_some() {
                status.push(
                    widget::button::standard("Cancel local operation")
                        .on_press(Message::CancelOperation)
                        .into(),
                );
            }
            header = header.push(widget::flex_row(status).spacing(spacing.space_s));
        } else if self.loading {
            header = header.push(widget::text::caption("Loading…"));
        }
        let wizard_feedback = self.page == Page::Overview
            && self.ai_setup_step.is_some()
            && !self.ai_setup_feedback.is_empty();
        let feedback = if wizard_feedback {
            &self.ai_setup_feedback
        } else {
            self.feedback.get(self.page)
        };
        if !feedback.is_empty() {
            header = header.push(
                widget::settings::section().add(
                    widget::row::with_capacity(2)
                        .push(
                            widget::scrollable(widget::text(feedback))
                                .height(Length::Fixed(64.0))
                                .width(Length::Fill),
                        )
                        .push(widget::button::text("Dismiss").on_press(Message::DismissFeedback))
                        .spacing(spacing.space_s),
                ),
            );
        }
        if self.vault_discard.is_some() {
            header = header
                .push(widget::text("Unsaved vault edits will be discarded."))
                .push(
                    widget::flex_row(vec![
                        widget::button::standard("Cancel")
                            .on_press(Message::VaultCancelDiscard)
                            .into(),
                        widget::button::suggested("Discard and continue")
                            .on_press(Message::VaultDiscard)
                            .into(),
                    ])
                    .spacing(spacing.space_s),
                );
        }
        match self.page {
            Page::Overview if self.ai_setup_step.is_some() => {
                let step = self.ai_setup_step.unwrap_or(0);
                header = header.push(
                    widget::flex_row(vec![
                        widget::button::standard("Back")
                            .on_press_maybe((!busy && step > 0).then_some(Message::AiSetupBack))
                            .into(),
                        widget::button::standard("Next")
                            .on_press_maybe(
                                (!busy
                                    && ((step == 0 && self.ai_setup_engine)
                                        || (step == 1 && !self.ai_setup_model.trim().is_empty())))
                                .then_some(Message::AiSetupNext),
                            )
                            .into(),
                        widget::button::standard("Disable AI")
                            .on_press_maybe(
                                (!busy && !self.ai_setup_override)
                                    .then_some(Message::AiSetupDisable),
                            )
                            .into(),
                        widget::button::standard("Close")
                            .on_press_maybe((!busy).then_some(Message::AiSetupClose))
                            .into(),
                    ])
                    .spacing(spacing.space_s),
                );
            }
            Page::Settings => {
                header = header
                    .push(
                        widget::text_input("Search settings…", &self.settings_search)
                            .on_input(Message::SearchSettings),
                    )
                    .push(
                        widget::flex_row(vec![
                            widget::button::suggested(format!(
                                "Save changes ({})",
                                self.setting_edits.len()
                            ))
                            .on_press_maybe(
                                (!busy
                                    && !self.setting_edits.is_empty()
                                    && self.json_inputs.is_empty())
                                .then_some(Message::SaveSettings),
                            )
                            .into(),
                            widget::button::standard("Reset changes")
                                .on_press_maybe(
                                    (!busy
                                        && (!self.setting_edits.is_empty()
                                            || !self.json_inputs.is_empty()))
                                    .then_some(Message::ResetSettings),
                                )
                                .into(),
                            widget::button::standard("Collapse all")
                                .on_press_maybe(
                                    self.settings_search
                                        .trim()
                                        .is_empty()
                                        .then_some(Message::CollapseSettingsGroups),
                                )
                                .into(),
                            widget::button::standard("Generate missing descriptions")
                                .on_press_maybe(
                                    (!busy && self.model_status == "ready")
                                        .then_some(Message::GenerateDescription),
                                )
                                .into(),
                        ])
                        .spacing(spacing.space_s),
                    );
            }
            Page::Secrets if self.vault_session.document.is_some() => {
                let session = &self.vault_session;
                header = header.push(
                    widget::flex_row(vec![
                        widget::button::suggested("Save encrypted vault")
                            .on_press_maybe(
                                (!busy && session.dirty && !session.password.0.is_empty())
                                    .then_some(Message::VaultSave),
                            )
                            .into(),
                        widget::button::standard("Lock")
                            .on_press_maybe((!busy).then_some(Message::VaultLock))
                            .into(),
                    ])
                    .spacing(spacing.space_s),
                );
            }
            Page::Deploy => {
                let ready =
                    deployment_ready(busy, &self.selected_hosts, self.all_tasks, &self.selected);
                header = header.push(widget::text::caption(format!(
                    "{} hosts · {}",
                    self.selected_hosts.len(),
                    if self.all_tasks {
                        "All configured tasks".into()
                    } else {
                        format!("{} tasks selected", self.selected.len())
                    }
                )));
                if self.confirm_apply {
                    header = header.push(
                        widget::flex_row(vec![
                            widget::button::suggested("Confirm apply")
                                .on_press_maybe(ready.then_some(Message::ConfirmApply))
                                .into(),
                            widget::button::standard("Cancel")
                                .on_press(Message::CancelApply)
                                .into(),
                        ])
                        .spacing(spacing.space_s),
                    );
                } else {
                    header = header.push(
                        widget::flex_row(vec![
                            widget::button::standard("Configure")
                                .on_press_maybe(
                                    self.show_deployment_results
                                        .then_some(Message::ShowDeploymentResults(false)),
                                )
                                .into(),
                            widget::button::standard("Results")
                                .on_press_maybe(
                                    (!self.show_deployment_results)
                                        .then_some(Message::ShowDeploymentResults(true)),
                                )
                                .into(),
                            widget::button::suggested("Preview changes")
                                .on_press_maybe(ready.then_some(Message::Preview))
                                .into(),
                            widget::button::standard("Apply…")
                                .on_press_maybe(ready.then_some(Message::RequestApply))
                                .into(),
                            widget::button::standard("Generate missing descriptions")
                                .on_press_maybe(
                                    (!busy && self.model_status == "ready")
                                        .then_some(Message::GenerateDescription),
                                )
                                .into(),
                        ])
                        .spacing(spacing.space_s),
                    );
                }
            }
            _ => {}
        }
        widget::column::with_capacity(2)
            .push(header.padding(spacing.space_m))
            .push(
                widget::scrollable(body.padding(spacing.space_m))
                    .id(self.body_scroll.clone())
                    .height(Length::Fill),
            )
            .height(Length::Fill)
            .width(Length::Fill)
            .into()
    }

    fn update(&mut self, message: Message) -> Task<cosmic::Action<Message>> {
        if self.running && !allowed_during_operation(&message) {
            return Task::none();
        }
        match message {
            Message::ProjectPathChanged(path) => {
                self.entry_paths = project_config_file()
                    .and_then(|file| {
                        PathBuf::from(&path)
                            .canonicalize()
                            .ok()
                            .map(|root| remembered_entries(&file, &root))
                    })
                    .unwrap_or_default();
                self.project_path = path;
            }
            Message::InventoryPathChanged(path) => self.entry_paths[0] = path,
            Message::DeploymentPathChanged(path) => self.entry_paths[1] = path,
            Message::OpenCheckout => {
                if self.vault_session.has_unsaved() {
                    self.vault_discard = Some(2);
                    return Task::none();
                }
                match repository_root(&PathBuf::from(&self.project_path), &self.entry_paths) {
                    Ok(root) => {
                        let persistence = remember_project(&root, &self.entry_paths);
                        self.checkout = root.display().to_string();
                        self.active_entries = self.entry_paths.clone();
                        self.feedback = PageFeedback::default();
                        self.picker_open = false;
                        self.search.clear();
                        self.catalog.clear();
                        self.hosts.clear();
                        self.hosts_initialized = false;
                        self.selected_hosts.clear();
                        self.selected.clear();
                        self.all_tasks = true;
                        self.host_groups.clear();
                        self.host_warnings.clear();
                        self.host_search.clear();
                        self.show_deployment_results = false;
                        self.review_targets = false;
                        self.host_page = 0;
                        self.settings.clear();
                        self.config_files = Value::Null;
                        self.setting_edits.clear();
                        self.list_inputs.clear();
                        self.json_inputs.clear();
                        self.list_editing.clear();
                        self.settings_search.clear();
                        self.settings_open.clear();
                        self.lists_open.clear();
                        self.advanced_settings_open = false;
                        self.show_setting_references = false;
                        self.overview = Value::Null;
                        self.project_analysis = Value::Null;
                        self.description_quality = Value::Null;
                        self.quality_details_open = false;
                        self.description_details_open.clear();
                        self.model_status.clear();
                        self.project_advice.clear();
                        self.deployment_advice.clear();
                        self.deployment_output.clear();
                        self.last_deployment_analysis = Value::Null;
                        self.vault_session.lock();
                        self.vault_editor = Default::default();
                        self.vault = Value::Null;
                        self.confirm_apply = false;
                        let task = self.reload();
                        if let Err(error) = persistence {
                            self.feedback.set(
                                Page::Overview,
                                format!("Project opened but could not save selection: {error}"),
                            );
                        }
                        return task;
                    }
                    Err(error) => self.feedback.set(Page::Overview, error),
                }
            }
            Message::HostSelected(host, checked) => {
                if !self.loading && self.hosts.contains(&host) {
                    self.selected_hosts.retain(|item| item != &host);
                    if checked {
                        self.selected_hosts.push(host);
                    }
                    self.confirm_apply = false;
                }
            }
            Message::SelectAllHosts(checked) => {
                if !self.loading {
                    self.selected_hosts = if checked {
                        self.hosts.clone()
                    } else {
                        Vec::new()
                    };
                    self.confirm_apply = false;
                }
            }
            Message::SelectGroup(name, checked) => {
                if !self.loading
                    && let Some(members) = self.host_groups.get(&name)
                {
                    let mut selected: std::collections::BTreeSet<_> =
                        self.selected_hosts.iter().cloned().collect();
                    for host in members {
                        if checked {
                            selected.insert(host.clone());
                        } else {
                            selected.remove(host);
                        }
                    }
                    self.selected_hosts = selected.into_iter().collect();
                    self.confirm_apply = false;
                }
            }
            Message::SearchHosts(query) => {
                self.host_search = query;
                self.host_page = 0;
            }
            Message::ShowDeploymentResults(show) => {
                self.show_deployment_results = show;
                self.confirm_apply = false;
                self.picker_open = false;
                return self.scroll_to_top();
            }
            Message::ReviewTargets => self.review_targets = !self.review_targets,
            Message::HostPage(page) => self.host_page = page,
            Message::SelectMatchingHosts => {
                if !self.loading {
                    let mut selected: std::collections::BTreeSet<_> =
                        self.selected_hosts.iter().cloned().collect();
                    selected.extend(self.matching_hosts().into_iter().cloned());
                    self.selected_hosts = selected.into_iter().collect();
                    self.confirm_apply = false;
                }
            }
            Message::CancelOperation => {
                if let Some(sender) = self.cancel_operation.take() {
                    self.running_label = if sender.send(()).is_ok() {
                        "Cancellation requested; waiting for local process to exit…".into()
                    } else {
                        "Operation is already finishing…".into()
                    };
                }
            }
            Message::RefreshModelStatus => return self.reload(),
            Message::AiSetupOpen => {
                self.ai_setup_step = Some(0);
                self.ai_setup_tested = false;
                let operation = self.ai_setup_action(0, vec!["ai-setup-status".into()]);
                return Task::batch([operation, self.scroll_to_top()]);
            }
            Message::AiSetupClose => {
                self.ai_setup_step = None;
                return self.scroll_to_top();
            }
            Message::AiSetupNext => {
                if let Some(step) = self.ai_setup_step {
                    self.ai_setup_step = Some((step + 1).min(2));
                }
                return self.scroll_to_top();
            }
            Message::AiSetupBack => {
                if let Some(step) = self.ai_setup_step {
                    self.ai_setup_step = Some(step.saturating_sub(1));
                }
                return self.scroll_to_top();
            }
            Message::AiSetupModel(model) => {
                self.ai_setup_model = model;
                self.ai_setup_tested = false;
                self.ai_setup_feedback.clear();
            }
            Message::AiSetupDownload => {
                self.ai_setup_tested = false;
                return self.ai_setup_action(3, vec!["ai-setup-download".into()]);
            }
            Message::AiSetupTest => {
                self.ai_setup_tested = false;
                return self.ai_setup_action(
                    1,
                    vec!["ai-setup-test".into(), self.ai_setup_model.trim().into()],
                );
            }
            Message::AiSetupSave | Message::AiSetupDisable => {
                let disable = matches!(message, Message::AiSetupDisable);
                if self.ai_setup_override || (!disable && !self.ai_setup_tested) {
                    return Task::none();
                }
                let model = if disable {
                    String::new()
                } else {
                    self.ai_setup_model.trim().into()
                };
                return self.ai_setup_action(2, vec!["ai-setup-save".into(), model]);
            }
            Message::AiSetupFinished(kind, result) => {
                self.finish_operation();
                match result {
                    Ok(value) if kind == 0 => {
                        self.ai_setup_engine = value["engine"].as_bool() == Some(true);
                        self.ai_setup_download_ready =
                            value["download_ready"].as_bool() == Some(true);
                        self.ai_setup_resources = format!(
                            "Available RAM: {} GiB; free disk: {} GiB. Download requires at least 3 GiB RAM and 2 GiB disk.",
                            value["download_ram_gib"].as_u64().unwrap_or(0),
                            value["download_disk_gib"].as_u64().unwrap_or(0)
                        );
                        self.ai_setup_override = value["override"].as_bool() == Some(true);
                        self.ai_setup_model = value["model"].as_str().unwrap_or("").into();
                        self.ai_setup_models =
                            value["models"].as_array().cloned().unwrap_or_default();
                        self.ai_setup_feedback.clear();
                    }
                    Ok(value) if kind == 3 => {
                        self.ai_setup_model = value["model"].as_str().unwrap_or("").into();
                        self.ai_setup_models =
                            value["models"].as_array().cloned().unwrap_or_default();
                        self.ai_setup_download_ready = false;
                        self.ai_setup_feedback =
                            "Model verified. Continue to test inference.".into();
                    }
                    Ok(value) if kind == 1 => {
                        self.ai_setup_tested = value["status"].as_str() == Some("generated");
                        self.ai_setup_feedback = format!(
                            "Inference test: {}",
                            value["status"].as_str().unwrap_or("failed")
                        );
                        if let Some(code) = value["exit_code"].as_i64() {
                            self.ai_setup_feedback
                                .push_str(&format!(" (exit code {code})"));
                        }
                        if let Some(detail) = value["detail"].as_str() {
                            self.ai_setup_feedback.push_str(": ");
                            self.ai_setup_feedback.push_str(detail);
                        }
                    }
                    Ok(value) => {
                        match save_feedback(
                            &value,
                            "AI preferences saved.",
                            "AI preferences unchanged.",
                        ) {
                            Ok(message) => {
                                self.ai_setup_step = None;
                                self.feedback.set(Page::Overview, message.into());
                                return self.reload();
                            }
                            Err(error) => self.ai_setup_feedback = error.into(),
                        }
                    }
                    Err(error) => self.ai_setup_feedback = error,
                }
            }
            Message::GenerateProjectAdvice(refresh) => {
                if self.loading || self.model_status != "ready" {
                    return Task::none();
                }
                let mut args = vec!["project-advice".into()];
                if refresh {
                    args.push("--refresh".into());
                }
                return self.execute_advice(Page::Diagnostics, args);
            }
            Message::ExplainFailure(refresh) => {
                if self.loading
                    || self.model_status != "ready"
                    || self.last_deployment_analysis["successful"].as_bool() != Some(false)
                {
                    return Task::none();
                }
                let mut args = vec![
                    "explain-deployment".into(),
                    self.last_deployment_analysis.to_string(),
                ];
                if refresh {
                    args.push("--refresh".into());
                }
                return self.execute_advice(Page::Deploy, args);
            }
            Message::RegenerateDescription(id) => {
                if self.page != Page::Settings || self.loading || self.model_status != "ready" {
                    return Task::none();
                }
                if self.settings.iter().any(|setting| {
                    setting["id"].as_str() == Some(id.as_str())
                        && can_regenerate_description(setting)
                }) {
                    return self.execute(
                        Page::Settings,
                        vec![
                            "generate-description".into(),
                            "settings".into(),
                            "--setting".into(),
                            id,
                        ],
                    );
                }
            }
            Message::ToggleDescriptionDetails(id) => {
                toggle_settings_scope(&mut self.description_details_open, id);
            }
            Message::ToggleDescriptionQuality => {
                self.quality_details_open = !self.quality_details_open;
            }
            Message::GenerateDescription => {
                if self.loading || self.model_status != "ready" {
                    return Task::none();
                }
                let kind = if self.page == Page::Deploy {
                    "tasks"
                } else {
                    "settings"
                };
                return self.execute(self.page, vec!["generate-description".into(), kind.into()]);
            }
            Message::SearchTasks(query) => self.search = query,
            Message::ToggleTaskPicker => {
                self.picker_open = !self.picker_open;
                self.search.clear();
                self.confirm_apply = false;
            }
            Message::CloseTaskPicker => {
                self.picker_open = false;
                self.search.clear();
            }
            Message::SelectAllTasks => {
                self.selected.clear();
                self.all_tasks = true;
                self.confirm_apply = false;
            }
            Message::TaskSelected(path) => {
                if self.catalog.iter().any(|task| {
                    task_path(task) == path && task["selectable"].as_bool() == Some(true)
                }) {
                    self.all_tasks = false;
                    if self.selected.contains(&path) {
                        self.selected.retain(|item| item != &path);
                    } else {
                        self.selected.push(path);
                    }
                    self.confirm_apply = false;
                }
            }
            Message::RemoveTask(path) => {
                self.selected.retain(|item| item != &path);
                self.confirm_apply = false;
            }
            Message::Preview | Message::ConfirmApply => {
                if !deployment_ready(
                    self.loading,
                    &self.selected_hosts,
                    self.all_tasks,
                    &self.selected,
                ) || (matches!(message, Message::ConfirmApply) && !self.confirm_apply)
                {
                    return Task::none();
                }
                if !self.selected_hosts.is_empty() {
                    let args = deployment_args(
                        &self.selected_hosts,
                        &self.selected.join(","),
                        matches!(message, Message::ConfirmApply),
                    );
                    self.confirm_apply = false;
                    self.picker_open = false;
                    return self.execute_deployment(args);
                }
            }
            Message::RequestApply => {
                self.show_deployment_results = false;
                self.confirm_apply = deployment_ready(
                    self.loading,
                    &self.selected_hosts,
                    self.all_tasks,
                    &self.selected,
                );
                return self.scroll_to_top();
            }
            Message::CancelApply => {
                self.confirm_apply = false;
                return self.scroll_to_top();
            }
            Message::SettingChanged(name, value) => {
                if let Some(setting) = self.settings.iter().find(|item| {
                    item["id"].as_str() == Some(&name) && item["editable"].as_bool() == Some(true)
                }) {
                    if value == setting_text(setting) {
                        self.setting_edits.remove(&name);
                    } else {
                        self.setting_edits.insert(name, value);
                    }
                }
            }
            Message::SearchSettings(query) => {
                self.settings_search = query;
                return self.scroll_to_top();
            }
            Message::ToggleSettingsGroup(group) => {
                toggle_settings_scope(&mut self.settings_open, group);
            }
            Message::CollapseSettingsGroups => {
                self.settings_open.clear();
                self.lists_open.clear();
                self.description_details_open.clear();
                self.advanced_settings_open = false;
            }
            Message::ToggleList(id) => toggle_settings_scope(&mut self.lists_open, id),
            Message::ToggleAdvancedSettings => {
                self.advanced_settings_open = !self.advanced_settings_open;
                return self.scroll_to_top();
            }
            Message::ToggleSettingReferences => {
                self.show_setting_references = !self.show_setting_references;
            }
            Message::DismissFeedback => {
                if self.page == Page::Overview
                    && self.ai_setup_step.is_some()
                    && !self.ai_setup_feedback.is_empty()
                {
                    self.ai_setup_feedback.clear();
                } else {
                    self.feedback.set(self.page, String::new());
                }
            }
            Message::ToggleJsonEditor(id) => {
                if self.json_inputs.remove(&id).is_none() {
                    if let Some(setting) = self.settings.iter().find(|setting| {
                        setting["id"].as_str() == Some(&id)
                            && setting["editable"].as_bool() == Some(true)
                            && matches!(setting["kind"].as_str(), Some("mapping" | "json"))
                    }) {
                        let value = self.setting_edits.get(&id).cloned().unwrap_or_else(|| {
                            serde_json::to_string_pretty(&setting["value"]).unwrap_or_default()
                        });
                        self.json_inputs
                            .insert(id, cosmic::widget::text_editor::Content::with_text(&value));
                    }
                }
            }
            Message::JsonInput(id, action) => {
                if let Some(content) = self.json_inputs.get_mut(&id) {
                    content.perform(action);
                }
            }
            Message::StageJson(id) => {
                if let Some(content) = self.json_inputs.get(&id) {
                    let raw = content.text();
                    let Some(value) = strict_json(&raw) else {
                        self.feedback
                            .set(Page::Settings, "Invalid JSON or duplicate keys.".into());
                        return Task::none();
                    };
                    let Some(setting) = self.settings.iter().find(|setting| {
                        setting["id"].as_str() == Some(&id)
                            && setting["editable"].as_bool() == Some(true)
                    }) else {
                        return Task::none();
                    };
                    let valid = match setting["kind"].as_str() {
                        Some("mapping") => value.as_object().is_some_and(|items| {
                            items
                                .iter()
                                .all(|(key, item)| mapping_tag_key(key) && mapping_tag_value(item))
                        }),
                        Some("json") => {
                            (value.is_array() && setting["value"].is_array())
                                || (value.is_object() && setting["value"].is_object())
                        }
                        _ => false,
                    };
                    if !valid {
                        self.feedback.set(
                            Page::Settings,
                            "JSON must match the setting's collection type.".into(),
                        );
                        return Task::none();
                    }
                    if value == setting["value"] {
                        self.setting_edits.remove(&id);
                    } else {
                        self.setting_edits.insert(id.clone(), raw);
                    }
                    self.json_inputs.remove(&id);
                    self.list_editing.remove(&id);
                    if let Some(content) = self.list_inputs.get_mut(&id) {
                        *content = Default::default();
                    }
                }
            }
            Message::ListInput(id, action) => {
                if let Some(content) = self.list_inputs.get_mut(&id) {
                    content.perform(action);
                }
            }
            Message::EditListItem(id, index) => {
                if let Some(item) = self.current_list(&id).get(index) {
                    self.list_inputs.insert(
                        id.clone(),
                        cosmic::widget::text_editor::Content::with_text(item),
                    );
                    self.list_editing.insert(id, index);
                }
            }
            Message::RemoveListItem(id, index) => {
                let mut items = self.current_list(&id);
                if index < items.len() {
                    items.remove(index);
                    self.list_editing.remove(&id);
                    self.list_inputs.insert(id.clone(), Default::default());
                    let _ = self.set_list(id, items);
                }
            }
            Message::AddListItems(id) => {
                if let Some(content) = self.list_inputs.get(&id) {
                    let mut items = self.current_list(&id);
                    if !apply_list_input(
                        &mut items,
                        &content.text(),
                        self.list_editing.get(&id).copied(),
                    ) {
                        self.feedback
                            .set(Page::Settings, "Enter a unique nonempty entry.".into());
                        return Task::none();
                    }
                    if !self.set_list(id.clone(), items) {
                        self.feedback.set(
                            Page::Settings,
                            "Enter unique keys with valid JSON values.".into(),
                        );
                        return Task::none();
                    }
                    self.list_editing.remove(&id);
                    self.list_inputs.insert(id, Default::default());
                }
            }
            Message::CancelListEdit(id) => {
                self.list_editing.remove(&id);
                self.list_inputs.insert(id, Default::default());
            }
            Message::ResetSettings => {
                self.setting_edits.clear();
                self.json_inputs.clear();
                self.feedback
                    .set(Page::Settings, "Pending changes reset.".into());
                self.list_editing.clear();
                for content in self.list_inputs.values_mut() {
                    *content = Default::default();
                }
            }
            Message::SaveSettings => {
                if !self.loading && !self.setting_edits.is_empty() && self.json_inputs.is_empty() {
                    let mut changes = Vec::new();
                    for setting in &self.settings {
                        let id = setting["id"].as_str().unwrap_or("");
                        if let Some(raw) = self.setting_edits.get(id) {
                            match setting_edit_value(setting, raw) {
                                Ok(value) => changes.push(serde_json::json!({
                                    "id": id, "value": value,
                                    "expected": setting["value"], "present": setting["present"],
                                })),
                                Err(error) => {
                                    self.feedback.set(Page::Settings, error);
                                    return Task::none();
                                }
                            }
                        }
                    }
                    return self.execute(
                        Page::Settings,
                        vec![
                            "save-settings".into(),
                            serde_json::json!(changes).to_string(),
                        ],
                    );
                }
            }
            Message::OpenConfig(key, relative) => {
                self.begin_operation("Opening configuration…", false);
                return Task::perform(
                    open_settings(
                        self.checkout.clone(),
                        self.active_entries.clone(),
                        key,
                        relative,
                    ),
                    |result| Message::Finished(Page::Settings, result),
                )
                .map(cosmic::Action::App);
            }
            Message::CheckConfigurationDrift => {
                return self.execute(Page::Diagnostics, vec!["configuration-drift".into()]);
            }
            Message::ValidateSettings => {
                return self.execute(self.page, vec!["validate-all-config".into()]);
            }
            Message::VaultEdit => {
                if self.vault_session.has_unsaved() {
                    self.vault_discard = Some(1);
                    return Task::none();
                }
                self.vault_session.lock();
                self.vault_editor = Default::default();
                return self.execute(Page::Secrets, vec!["vault-edit".into()]);
            }
            Message::VaultPassword(value) => {
                self.vault_session.password = value;
                self.vault_session.touch();
            }
            Message::VaultCache(index) => {
                self.vault_session.set_mode(CacheMode::from_index(index));
            }
            Message::VaultTimeout(index) => self.vault_session.set_timeout(index),
            Message::VaultLock => {
                if self.vault_session.has_unsaved() {
                    self.vault_discard = Some(0);
                } else {
                    self.vault_session.lock();
                    self.vault_editor = Default::default();
                }
            }
            Message::VaultCancelDiscard => self.vault_discard = None,
            Message::VaultDiscard => {
                let Some(action) = self.vault_discard.take() else {
                    return Task::none();
                };
                self.vault_session.lock();
                self.vault_editor = Default::default();
                match action {
                    1 => return self.execute(Page::Secrets, vec!["vault-edit".into()]),
                    2 => return self.update(Message::OpenCheckout),
                    _ => {}
                }
            }
            Message::VaultJson(action) => {
                if self.vault_session.document.is_some() {
                    self.vault_editor.perform(action.0);
                    self.vault_session
                        .update_json(SecretText(self.vault_editor.text()));
                }
            }
            Message::VaultUnlock | Message::VaultSave => {
                let save = matches!(message, Message::VaultSave);
                let session = &mut self.vault_session;
                if session.password.0.is_empty()
                    || (save && (!session.dirty || session.document.is_none()))
                {
                    return Task::none();
                }
                let request = session.request(save);
                let epoch = session.epoch;
                self.begin_operation("Working with encrypted vault…", false);
                return Task::perform(
                    vault::exchange(self.checkout.clone(), request),
                    move |result| Message::VaultFinished(save, epoch, result),
                )
                .map(cosmic::Action::App);
            }
            Message::VaultFinished(save, epoch, result) => {
                self.finish_operation();
                if epoch != self.vault_session.epoch {
                    return Task::none();
                }
                match result {
                    Ok(value) if save => {
                        let message =
                            match save_feedback(&value.0, "Vault saved.", "Vault unchanged.") {
                                Ok(message) => message,
                                Err(error) => {
                                    self.feedback.set(Page::Secrets, error.into());
                                    return Task::none();
                                }
                            };
                        let Some(revision) = value.0["revision"].as_str() else {
                            self.feedback.set(
                                Page::Secrets,
                                "Missing vault revision; lock and unlock again.".into(),
                            );
                            return Task::none();
                        };
                        self.vault_session.revision = revision.into();
                        self.vault_session.dirty = false;
                        self.vault_session.mark_saved();
                        self.feedback.set(Page::Secrets, message.into());
                    }
                    Ok(value) => {
                        if let Err(error) = self.vault_session.accept_unlock(value.0) {
                            self.vault_session.lock();
                            self.vault_editor = Default::default();
                            self.feedback.set(Page::Secrets, error);
                        } else {
                            self.vault_editor = cosmic::widget::text_editor::Content::with_text(
                                &self.vault_session.input.0,
                            );
                            self.feedback.set(Page::Secrets, "Vault unlocked.".into());
                            return Self::vault_timer(epoch);
                        }
                    }
                    Err(error) => {
                        self.vault_session.password.clear();
                        self.feedback.set(Page::Secrets, error);
                    }
                }
            }
            Message::VaultTick(epoch) => {
                if epoch == self.vault_session.epoch && self.vault_session.document.is_some() {
                    if self
                        .vault_session
                        .remaining()
                        .is_some_and(|remaining| remaining.is_zero())
                        && !self.running
                    {
                        self.vault_session.lock();
                        self.vault_editor = Default::default();
                        self.feedback.set(
                            Page::Secrets,
                            "Vault automatically locked; unsaved edits discarded.".into(),
                        );
                    } else {
                        return Self::vault_timer(epoch);
                    }
                }
            }
            Message::VaultCreate => {
                return self.execute(Page::Secrets, vec!["vault-create".into()]);
            }
            Message::Loaded(generation, page, result) => {
                if generation != self.generation || page != self.page {
                    return Task::none();
                }
                self.loading = false;
                match result {
                    Ok(values) => match page {
                        Page::Overview => {
                            self.overview = values[0].clone();
                            self.model_status = values[1]["status"].as_str().unwrap_or("").into();
                        }
                        Page::Diagnostics => {
                            self.project_analysis = values[0].clone();
                            self.model_status = values[1]["status"].as_str().unwrap_or("").into();
                            self.description_quality = values[2].clone();
                        }
                        Page::Deploy => {
                            self.catalog = values[0].as_array().cloned().unwrap_or_default();
                            self.project_analysis = values[2].clone();
                            self.model_status = values[3]["status"].as_str().unwrap_or("").into();
                            self.hosts = values[1]["hosts"]
                                .as_array()
                                .into_iter()
                                .flatten()
                                .filter_map(|value| value.as_str().map(str::to_owned))
                                .collect();
                            self.host_groups = serde_json::from_value(values[1]["groups"].clone())
                                .unwrap_or_default();
                            self.host_warnings =
                                serde_json::from_value(values[1]["warnings"].clone())
                                    .unwrap_or_default();
                            self.selected_hosts.retain(|host| self.hosts.contains(host));
                            if !self.hosts_initialized {
                                self.selected_hosts =
                                    self.hosts.first().cloned().into_iter().collect();
                                self.hosts_initialized = true;
                            }
                            if self.selected.iter().any(|path| {
                                !self.catalog.iter().any(|task| {
                                    task_path(task) == path
                                        && task["selectable"].as_bool() == Some(true)
                                })
                            }) {
                                self.selected.clear();
                                self.all_tasks = false;
                                self.feedback.set(page, "Task availability changed. Review the selection before deploying.".into());
                                self.selected_hosts.clear();
                            }
                        }
                        Page::Settings => {
                            self.config_files = values[1].clone();
                            self.project_analysis = values[2].clone();
                            self.model_status = values[3]["status"].as_str().unwrap_or("").into();
                            if self.setting_edits.is_empty() && self.json_inputs.is_empty() {
                                self.settings = values[0].as_array().cloned().unwrap_or_default();
                                self.list_inputs = self
                                    .settings
                                    .iter()
                                    .filter(|setting| {
                                        matches!(setting["kind"].as_str(), Some("list" | "mapping"))
                                    })
                                    .filter_map(|setting| {
                                        setting["id"]
                                            .as_str()
                                            .map(|id| (id.to_owned(), Default::default()))
                                    })
                                    .collect();
                                self.list_editing.clear();
                                self.json_inputs.clear();
                            } else {
                                refresh_setting_descriptions(&mut self.settings, &values[0]);
                            }
                        }
                        Page::Secrets => self.vault = values[0].clone(),
                    },
                    Err(error) => {
                        self.project_analysis = Value::Null;
                        self.model_status.clear();
                        if matches!(page, Page::Deploy) {
                            self.hosts.clear();
                            self.host_groups.clear();
                            self.host_warnings.clear();
                            self.selected_hosts.clear();
                        }
                        if page == Page::Settings {
                            self.settings.clear();
                        }
                        if page == Page::Secrets {
                            self.vault = Value::Null;
                        }
                        self.feedback.set(page, error);
                    }
                }
            }
            Message::AdviceFinished(page, result) => {
                self.finish_operation();
                let message = result
                    .map(|value| advice_result(&value))
                    .unwrap_or_else(|error| format!("Error: {error}"));
                match page {
                    Page::Diagnostics => self.project_advice = message.clone(),
                    Page::Deploy => self.deployment_advice = message.clone(),
                    _ => {}
                }
                self.feedback.set(page, message);
            }
            Message::DeploymentFinished(result) => {
                self.finish_operation();
                self.show_deployment_results = true;
                match result {
                    Ok(value) => {
                        self.last_deployment_analysis = value["analysis"].clone();
                        self.deployment_output = deployment_result(&value)
                            .unwrap_or_else(|error| format!("Error: {error}"));
                        self.feedback.set(
                            Page::Deploy,
                            self.deployment_output
                                .lines()
                                .next()
                                .unwrap_or("Deployment result available")
                                .to_owned(),
                        );
                    }
                    Err(error) => {
                        self.feedback.set(Page::Deploy, format!("Error: {error}"));
                        self.deployment_output = format!("Error: {error}");
                    }
                }
                if self.page == Page::Deploy {
                    return self.scroll_to_top();
                }
            }
            Message::Finished(page, result) => {
                self.finish_operation();
                if page == Page::Settings
                    && result.as_ref().is_ok_and(|message| {
                        message == "Settings saved." || message == "No changes needed."
                    })
                {
                    self.setting_edits.clear();
                }
                let descriptions = result
                    .as_ref()
                    .is_ok_and(|message| message.starts_with("Description analysis:"));
                self.feedback.set(
                    page,
                    result.unwrap_or_else(|error| format!("Error: {error}")),
                );
                if self.page == page
                    && (descriptions || matches!(page, Page::Settings | Page::Secrets))
                {
                    return self.reload();
                }
            }
        }
        Task::none()
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::time::{SystemTime, UNIX_EPOCH};

    #[test]
    fn description_metadata_refresh_preserves_values_and_clears_stale_sources() {
        let mut settings = vec![serde_json::json!({
            "id": "node:app.enabled", "value": false,
            "description": "Old answer", "description_sources": ["old.py"],
        })];
        let catalog = serde_json::json!([{
            "id": "node:app.enabled", "value": true, "description": "New answer",
            "description_status": "cached", "description_sources": ["tasks/app.py", "docs/app.md"],
        }]);
        refresh_setting_descriptions(&mut settings, &catalog);
        assert_eq!(settings[0]["value"], false);
        assert_eq!(settings[0]["description"], "New answer");
        assert!(can_regenerate_description(&settings[0]));
        refresh_setting_descriptions(
            &mut settings,
            &serde_json::json!([{
                "id": "node:app.enabled", "description": "", "description_status": "no-evidence",
            }]),
        );
        assert!(settings[0]["description_sources"].is_null());
        assert!(!can_regenerate_description(&settings[0]));
    }

    #[test]
    fn description_quality_reports_missing_conflicts_and_failures_without_values() {
        let report = serde_json::json!({
            "counts": {"cached": 1, "no-evidence": 1},
            "missing": [{"path": "app.unknown", "status": "no-evidence", "value": "synthetic-private-89723"}],
            "conflicts": [{"path": "app.enabled", "sources": ["docs/app.md:2"]}],
            "failures": [{"path": "app.other", "status": "invalid-output"}],
        });
        let summary = description_quality_summary(&report);
        assert!(summary.contains("AI suggestion available: 1"));
        assert!(summary.contains("Documentation conflicts: 1"));
        let details = description_quality_details(&report);
        assert!(details.contains("app.unknown: No matched task usage"));
        assert!(details.contains("docs/app.md:2"));
        assert!(details.contains("app.other: Invalid answer"));
        assert!(!details.contains("synthetic-private-89723"));
        assert_eq!(
            description_quality_details(&serde_json::json!({"error": "Report unavailable."})),
            "Report unavailable."
        );
        assert!(!can_regenerate_description(
            &serde_json::json!({"description_status":"documented", "description_sources":["x.py"]})
        ));
    }

    #[test]
    fn mapping_tags_keep_json_types_and_reject_duplicate_keys() {
        let items = mapping_items(r#"{"vm.swappiness":10,"hosts":["one","two"],"flag":false}"#);
        assert_eq!(
            mapping_value(&items),
            Some(serde_json::json!({"vm.swappiness":10,"hosts":["one","two"],"flag":false}))
        );
        assert!(mapping_value(&["x = 1".into(), "x = 2".into()]).is_none());
        assert!(mapping_value(&["x = invalid".into()]).is_none());
        assert!(mapping_value(&["x = {\"a\": 1}".into()]).is_none());
        assert!(strict_json(r#"{"x":1,"x":2}"#).is_none());
        assert!(strict_json(r#"[{"x":1,"x":2}]"#).is_none());
        assert_eq!(
            strict_json(r#"[null,true,-4,2.5,"text"]"#),
            Some(serde_json::json!([null, true, -4, 2.5, "text"]))
        );
    }

    #[test]
    fn advanced_settings_controls_remain_available_during_operations() {
        assert!(allowed_during_operation(&Message::ToggleAdvancedSettings));
        assert!(allowed_during_operation(&Message::ToggleSettingReferences));
        assert!(allowed_during_operation(&Message::CollapseSettingsGroups));
        assert!(!allowed_during_operation(&Message::ValidateSettings));
        assert!(!allowed_during_operation(&Message::SaveSettings));
        assert!(!allowed_during_operation(&Message::OpenConfig(
            "group_data/node.py".into(),
            "group_data/node.py".into(),
        )));
    }

    #[test]
    fn settings_are_grouped_by_scope_not_setting_category() {
        let settings = vec![
            serde_json::json!({"scope": "local", "group": "local / apt", "id": "local:apt"}),
            serde_json::json!({"scope": "local", "group": "local / ssh", "id": "local:ssh"}),
            serde_json::json!({"scope": "host_data/node.py", "group": "host_data/node.py / ssh",
                               "id": "host_data/node.py:ssh"}),
        ];
        let groups = matching_settings(&settings, "");
        assert_eq!(groups.len(), 2);
        assert_eq!(groups["local"].len(), 2);
        assert_eq!(groups["host_data/node.py"].len(), 1);
        assert_eq!(matching_settings(&settings, " SSH ")["local"].len(), 1);
        assert_eq!(matching_settings(&settings, "node").len(), 1);
        assert!(matching_settings(&settings, "absent").is_empty());
        let mut open = Vec::new();
        toggle_settings_scope(&mut open, "local".into());
        toggle_settings_scope(&mut open, "host_data/node.py".into());
        toggle_settings_scope(&mut open, "local".into());
        assert_eq!(open, vec!["host_data/node.py".to_owned()]);
    }

    #[tokio::test]
    async fn cancellation_stops_inference_and_its_local_child() {
        let nonce = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .expect("clock after epoch")
            .as_nanos();
        let directory = std::env::temp_dir().join(format!(
            "pyinfra-manager-cancel-{}-{nonce}",
            std::process::id()
        ));
        std::fs::create_dir_all(&directory).expect("create isolated test directory");
        let started = directory.join("started");
        let marker = directory.join("finished");
        let mut command = Command::new("python3");
        command.args([
            "-I", "-c",
            "import pathlib, subprocess, sys; child = subprocess.Popen([sys.executable, '-c', 'import time, pathlib, sys; time.sleep(5); pathlib.Path(sys.argv[1]).touch()', sys.argv[2]]); pathlib.Path(sys.argv[1]).touch(); child.wait()",
        ]).arg(&started).arg(&marker);
        let (sender, receiver) = oneshot::channel();
        let operation = tokio::spawn(run_command(command, Some(receiver), false));
        for _ in 0..100 {
            if started.is_file() {
                break;
            }
            tokio::time::sleep(std::time::Duration::from_millis(20)).await;
        }
        let was_started = started.is_file();
        let _ = sender.send(());
        let result = tokio::time::timeout(std::time::Duration::from_secs(3), operation)
            .await
            .expect("cancelled process group exits")
            .expect("operation task completes");
        assert!(was_started);
        assert!(
            result
                .expect_err("cancelled operation")
                .contains("cancelled")
        );
        assert!(!marker.exists());
        std::fs::remove_dir_all(directory).expect("remove test directory");
    }

    #[test]
    fn refreshing_descriptions_preserves_staged_edit_snapshot() {
        let mut settings = vec![
            serde_json::json!({"id": "node:one", "value": false, "description": ""}),
            serde_json::json!({"id": "node:two", "value": 2, "description": "Original"}),
        ];
        let catalog = serde_json::json!([
            {"id": "node:one", "value": true, "description": "AI suggestion: Enable feature."},
            {"id": "node:three", "value": 3, "description": "Another setting"}
        ]);
        refresh_setting_descriptions(&mut settings, &catalog);
        assert_eq!(settings[0]["value"], false);
        assert_eq!(settings[0]["description"], "AI suggestion: Enable feature.");
        assert_eq!(settings[1]["description"], "Original");
        assert_eq!(settings.len(), 2);
    }

    #[test]
    fn save_feedback_distinguishes_changes_from_noops_and_invalid_results() {
        let changed = serde_json::json!({"changed": true});
        let unchanged = serde_json::json!({"changed": false});
        assert_eq!(
            save_feedback(&changed, "Vault saved.", "Vault unchanged."),
            Ok("Vault saved.")
        );
        assert_eq!(
            save_feedback(
                &unchanged,
                "AI preferences saved.",
                "AI preferences unchanged."
            ),
            Ok("AI preferences unchanged.")
        );
        assert!(save_feedback(&Value::Null, "Saved", "Unchanged").is_err());
        assert!(
            save_feedback(
                &serde_json::json!({"changed": "true"}),
                "Saved",
                "Unchanged"
            )
            .is_err()
        );
    }

    #[test]
    fn deployment_result_preserves_status_and_local_analysis() {
        let value = serde_json::json!({
            "returncode": 1,
            "stdout": "partial output",
            "stderr": "connection failed",
            "analysis": {"successful": false, "failure_signals": ["connection"]}
        });
        let result = deployment_result(&value).expect("structured deployment output");
        assert!(result.starts_with("Deployment failed (exit 1)"));
        assert!(result.contains("partial output"));
        assert!(result.contains("Advisory analysis"));
        assert!(deployment_result(&Value::Null).is_err());
        let success = serde_json::json!({"returncode": 0, "analysis": {"successful": true}});
        assert!(
            deployment_result(&success)
                .expect("successful output")
                .starts_with("Deployment completed")
        );
    }

    #[test]
    fn advice_result_reports_unavailability_without_inventing_a_description() {
        assert_eq!(
            advice_result(&serde_json::json!({"status": "disabled", "description": ""})),
            "Local AI: disabled."
        );
        assert_eq!(
            advice_result(
                &serde_json::json!({"status": "cached", "description": "Check connection."})
            ),
            "AI suggestion (cached): Check connection."
        );
    }

    #[test]
    fn read_only_setting_cannot_be_converted_to_an_edit() {
        let readonly = serde_json::json!({"editable": false, "kind": "readonly", "default": null});
        assert!(setting_edit_value(&readonly, "value").is_err());
        let ordinary = serde_json::json!({"editable": true, "kind": "text", "default": "old"});
        assert_eq!(
            setting_edit_value(&ordinary, "new").expect("ordinary edit"),
            serde_json::json!("new")
        );
    }

    #[test]
    fn analysis_summary_distinguishes_observed_and_inferred_paths() {
        let analysis = serde_json::json!({
            "references": {"feature.enabled": ["deploy.py"]},
            "inferred_references": {"feature.enabled": ["child.py"]},
            "includes": {"deploy.py": ["child.py"]},
            "warnings": {"child.py": ["Computed configuration key"]}
        });
        assert_eq!(
            analysis_paths(&analysis, "references", "feature.enabled"),
            vec!["deploy.py".to_owned()]
        );
        assert!(analysis_paths(&analysis, "references", "missing").is_empty());
        let summary = analysis_summary(&analysis);
        assert!(summary.contains("Observed configuration references"));
        assert!(summary.contains("Inferred alias references"));
        assert!(summary.contains("child.py: Computed configuration key"));
    }

    #[test]
    fn list_entries_preserve_order_and_quotes() {
        let mut items = vec!["git".to_owned()];
        assert!(apply_list_input(
            &mut items,
            "git\ncurl\nplugin, as:\"command\"",
            None
        ));
        assert_eq!(items, ["git", "curl", "plugin, as:\"command\""]);
        assert!(apply_list_input(&mut items, "htop", Some(1)));
        assert_eq!(items, ["git", "htop", "plugin, as:\"command\""]);
        assert!(!apply_list_input(&mut items, "git", Some(1)));
        assert_eq!(items[1], "htop");
    }

    #[test]
    fn picker_includes_unsafe_tasks_but_filters_names() {
        let catalog = vec![
            serde_json::json!({"path":"tasks/system.py","name":"System","group":"Core","selectable":true}),
            serde_json::json!({"path":"tasks/docker/helper.py","name":"Helper","group":"Docker","selectable":false}),
        ];
        assert_eq!(task_options(&catalog, "").len(), 2);
        assert_eq!(
            task_path(task_options(&catalog, "SYSTEM")[0]),
            "tasks/system.py"
        );
        assert_eq!(
            task_options(&catalog, "Helper")[0]["selectable"].as_bool(),
            Some(false)
        );
    }

    #[test]
    fn selected_task_arguments_never_fall_back_to_full_deployment() {
        assert_eq!(
            deployment_args(&["@local".into()], " , ", false),
            vec!["run", "@local", "--task", ""]
        );
        assert_eq!(
            deployment_args(&["@local".into()], "tasks/system.py", true),
            vec!["run", "@local", "--task", "tasks/system.py", "--apply"]
        );
    }

    #[test]
    fn deployment_arguments_include_every_selected_host() {
        assert_eq!(
            deployment_args(&["@local".into(), "server".into()], "", false),
            vec!["run", "@local", "server"]
        );
    }

    #[test]
    fn feedback_is_scoped_to_the_originating_page() {
        let mut feedback = PageFeedback::default();
        feedback.set(Page::Deploy, "deployment result".into());
        feedback.set(Page::Settings, "validation result".into());
        feedback.set(Page::Diagnostics, "diagnostic result".into());
        assert_eq!(feedback.get(Page::Diagnostics), "diagnostic result");
        assert_eq!(feedback.get(Page::Overview), "");
        assert_eq!(feedback.get(Page::Deploy), "deployment result");
        assert_eq!(feedback.get(Page::Settings), "validation result");
    }

    #[test]
    fn repository_root_rejects_an_incomplete_directory() {
        let path =
            std::env::temp_dir().join(format!("pyinfra-manager-incomplete-{}", std::process::id()));
        std::fs::create_dir_all(&path).expect("create test directory");
        let result = repository_root(&path, &Default::default());
        std::fs::remove_dir_all(&path).expect("remove test directory");
        assert!(result.is_err());
        assert!(result.unwrap_err().contains("Invalid Pyinfra project"));
    }

    #[test]
    fn project_preferences_preserve_separate_entrypoints_and_legacy_path() {
        let nonce = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .expect("clock after epoch")
            .as_nanos();
        let directory = std::env::temp_dir().join(format!(
            "pyinfra-manager-preferences-{}-{nonce}",
            std::process::id()
        ));
        std::fs::create_dir_all(&directory).expect("create test directory");
        let file = directory.join("repository");
        let first = directory.join("first");
        let second = directory.join("second");
        let entries = ["custom/hosts.py".into(), "custom/run.py".into()];
        let defaults: [String; 2] = Default::default();
        std::fs::write(&file, first.to_string_lossy().as_bytes()).expect("legacy preference");
        assert_eq!(super::remembered_entries(&file, &first), defaults);
        super::save_project(&file, &first, &entries).expect("save first project");
        super::save_project(&file, &second, &defaults).expect("save second project");
        assert_eq!(super::remembered_entries(&file, &first), entries);
        assert_eq!(super::remembered_entries(&file, &second), defaults);
        assert_eq!(super::remembered_entries(&file, &directory), defaults);
        let before = std::fs::read(&file).expect("read preferences");
        super::save_project(&file, &second, &defaults).expect("repeat save");
        assert_eq!(std::fs::read(&file).expect("read preferences"), before);
        use std::os::unix::fs::PermissionsExt;
        assert_eq!(
            std::fs::metadata(&file)
                .expect("preferences metadata")
                .permissions()
                .mode()
                & 0o777,
            0o600
        );
        let external = directory.join("external");
        std::fs::write(&external, "preserve").expect("external file");
        let link = directory.join("link");
        std::os::unix::fs::symlink(&external, &link).expect("symlink");
        assert!(super::save_project(&link, &first, &entries).is_err());
        assert_eq!(
            std::fs::read_to_string(external).expect("external content"),
            "preserve"
        );
        std::fs::remove_dir_all(directory).expect("remove test directory");
    }

    #[test]
    fn repository_root_accepts_explicit_entrypoints() {
        let nonce = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .expect("clock after epoch")
            .as_nanos();
        let path = std::env::temp_dir().join(format!(
            "pyinfra-manager-custom-{}-{nonce}",
            std::process::id()
        ));
        std::fs::create_dir_all(path.join("nested")).expect("create project");
        for relative in ["nested/machines.py", "nested/operations.py"] {
            std::fs::write(path.join(relative), "").expect("create entrypoint");
        }
        let entries = ["nested/machines.py".into(), "nested/operations.py".into()];
        assert!(repository_root(&path, &entries).is_ok());
        assert!(repository_root(&path, &["missing.py".into(), entries[1].clone()]).is_err());
        std::fs::remove_dir_all(path).expect("remove project");
    }

    #[test]
    fn repository_root_accepts_the_required_checkout_layout() {
        let nonce = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .expect("clock after epoch")
            .as_nanos();
        let path = std::env::temp_dir().join(format!(
            "pyinfra-manager-valid-{}-{nonce}",
            std::process::id()
        ));
        std::fs::create_dir_all(&path).expect("create project directory");
        for relative in ["deploy.py", "inventory.py"] {
            std::fs::write(path.join(relative), "").expect("create required file");
        }

        let result = repository_root(&path, &Default::default()).expect("valid checkout");
        assert_eq!(result, path.canonicalize().expect("canonical test path"));
        std::fs::remove_dir_all(path).expect("remove test checkout");
    }

    #[test]
    fn large_lists_require_explicit_expansion_but_small_lists_stay_accessible() {
        assert!(list_expanded(0, false));
        assert!(list_expanded(COLLAPSED_LIST_LIMIT, false));
        assert!(!list_expanded(COLLAPSED_LIST_LIMIT + 1, false));
        assert!(list_expanded(1000, true));
    }

    #[test]
    fn deployment_requires_explicit_targets_and_never_treats_empty_partial_selection_as_full() {
        let hosts = vec!["node".into()];
        let tasks = vec!["tasks/example.py".into()];
        assert!(!deployment_ready(false, &[], true, &[]));
        assert!(!deployment_ready(false, &hosts, false, &[]));
        assert!(!deployment_ready(true, &hosts, true, &tasks));
        assert!(deployment_ready(false, &hosts, true, &[]));
        assert!(deployment_ready(false, &hosts, false, &tasks));
    }

    #[test]
    fn settings_subgroups_separate_services_and_scopes() {
        let settings = [
            serde_json::json!({"path":"docker.miniflux.image"}),
            serde_json::json!({"path":"docker.miniflux.port"}),
            serde_json::json!({"path":"docker.forgejo.port"}),
            serde_json::json!({"path":"hostname"}),
        ];
        let refs: Vec<_> = settings.iter().collect();
        let groups = settings_subgroups(&refs);
        assert_eq!(groups["docker.miniflux"].len(), 2);
        assert_eq!(groups["docker.forgejo"].len(), 1);
        assert_eq!(groups[""].len(), 1);
        let mut open = Vec::new();
        let local = settings_subgroup_key("local", "docker.miniflux");
        let remote = settings_subgroup_key("remote", "docker.miniflux");
        toggle_settings_scope(&mut open, local.clone());
        assert!(open.contains(&local));
        assert!(!open.contains(&remote));
        toggle_settings_scope(&mut open, local);
        assert!(open.is_empty());
    }

    #[test]
    fn diagnostics_loads_analysis_separately_from_overview() {
        assert!(!Page::Overview.commands().contains(&"project-analysis"));
        assert!(Page::Diagnostics.commands().contains(&"project-analysis"));
        assert!(Page::Diagnostics.commands().contains(&"model-status"));
    }
}
