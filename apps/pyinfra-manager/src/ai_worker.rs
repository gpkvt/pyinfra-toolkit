//! Persistent, cancellable local AI backend, independent of ordinary page loads.
use serde_json::Value;
use std::path::PathBuf;
use std::process::Stdio;
use std::time::Duration;
use tokio::io::{AsyncBufReadExt, AsyncWriteExt, BufReader};
use tokio::process::{Child, ChildStdin, ChildStdout, Command};
use tokio::sync::{Mutex, oneshot};

static WORKER: Mutex<Option<Worker>> = Mutex::const_new(None);

pub fn backend_command() -> Command {
    let mut command = Command::new("python3");
    command.args([
        "-I",
        "-c",
        "import sys, types; ai = types.ModuleType('manager_ai'); sys.modules['manager_ai'] = ai; exec(sys.argv.pop(1), ai.__dict__); literals = types.ModuleType('manager_literals'); sys.modules['manager_literals'] = literals; exec(sys.argv.pop(1), literals.__dict__); support = types.ModuleType('manager_support'); sys.modules['manager_support'] = support; exec(sys.argv.pop(1), support.__dict__); edit = types.ModuleType('manager_edit'); sys.modules['manager_edit'] = edit; exec(sys.argv.pop(1), edit.__dict__); knowledge = types.ModuleType('manager_knowledge'); sys.modules['manager_knowledge'] = knowledge; exec(sys.argv.pop(1), knowledge.__dict__); grounding = types.ModuleType('manager_grounding'); sys.modules['manager_grounding'] = grounding; exec(sys.argv.pop(1), grounding.__dict__); descriptions = types.ModuleType('manager_description'); sys.modules['manager_description'] = descriptions; exec(sys.argv.pop(1), descriptions.__dict__); helpers = types.ModuleType('helpers'); helpers.__path__ = []; sys.modules['helpers'] = helpers; fontconfig_preferences = types.ModuleType('helpers.fontconfig_preferences'); sys.modules['helpers.fontconfig_preferences'] = fontconfig_preferences; setattr(helpers, 'fontconfig_preferences', fontconfig_preferences); exec(sys.argv.pop(1), fontconfig_preferences.__dict__); kdeconnect_preferences = types.ModuleType('helpers.kdeconnect_preferences'); sys.modules['helpers.kdeconnect_preferences'] = kdeconnect_preferences; setattr(helpers, 'kdeconnect_preferences', kdeconnect_preferences); exec(sys.argv.pop(1), kdeconnect_preferences.__dict__); apt_periodic = types.ModuleType('helpers.apt_periodic'); sys.modules['helpers.apt_periodic'] = apt_periodic; setattr(helpers, 'apt_periodic', apt_periodic); exec(sys.argv.pop(1), apt_periodic.__dict__); browser_resources = types.ModuleType('helpers.browser_resources'); sys.modules['helpers.browser_resources'] = browser_resources; setattr(helpers, 'browser_resources', browser_resources); exec(sys.argv.pop(1), browser_resources.__dict__); cosmic_outputs = types.ModuleType('helpers.cosmic_outputs'); sys.modules['helpers.cosmic_outputs'] = cosmic_outputs; setattr(helpers, 'cosmic_outputs', cosmic_outputs); exec(sys.argv.pop(1), cosmic_outputs.__dict__); cosmic_preferences = types.ModuleType('helpers.cosmic_preferences'); sys.modules['helpers.cosmic_preferences'] = cosmic_preferences; setattr(helpers, 'cosmic_preferences', cosmic_preferences); exec(sys.argv.pop(1), cosmic_preferences.__dict__); cups_preferences = types.ModuleType('helpers.cups_preferences'); sys.modules['helpers.cups_preferences'] = cups_preferences; setattr(helpers, 'cups_preferences', cups_preferences); exec(sys.argv.pop(1), cups_preferences.__dict__); desktop_preferences = types.ModuleType('helpers.desktop_preferences'); sys.modules['helpers.desktop_preferences'] = desktop_preferences; setattr(helpers, 'desktop_preferences', desktop_preferences); exec(sys.argv.pop(1), desktop_preferences.__dict__); editor_profiles = types.ModuleType('helpers.editor_profiles'); sys.modules['helpers.editor_profiles'] = editor_profiles; setattr(helpers, 'editor_profiles', editor_profiles); exec(sys.argv.pop(1), editor_profiles.__dict__); flatpak_config = types.ModuleType('helpers.flatpak_config'); sys.modules['helpers.flatpak_config'] = flatpak_config; setattr(helpers, 'flatpak_config', flatpak_config); exec(sys.argv.pop(1), flatpak_config.__dict__); git_preferences = types.ModuleType('helpers.git_preferences'); sys.modules['helpers.git_preferences'] = git_preferences; setattr(helpers, 'git_preferences', git_preferences); exec(sys.argv.pop(1), git_preferences.__dict__); github_repositories = types.ModuleType('helpers.github_repositories'); sys.modules['helpers.github_repositories'] = github_repositories; setattr(helpers, 'github_repositories', github_repositories); exec(sys.argv.pop(1), github_repositories.__dict__); mount_config = types.ModuleType('helpers.mount_config'); sys.modules['helpers.mount_config'] = mount_config; setattr(helpers, 'mount_config', mount_config); exec(sys.argv.pop(1), mount_config.__dict__); network_profiles = types.ModuleType('helpers.network_profiles'); sys.modules['helpers.network_profiles'] = network_profiles; setattr(helpers, 'network_profiles', network_profiles); exec(sys.argv.pop(1), network_profiles.__dict__); portable_preferences = types.ModuleType('helpers.portable_preferences'); sys.modules['helpers.portable_preferences'] = portable_preferences; setattr(helpers, 'portable_preferences', portable_preferences); exec(sys.argv.pop(1), portable_preferences.__dict__); scanner_preferences = types.ModuleType('helpers.scanner_preferences'); sys.modules['helpers.scanner_preferences'] = scanner_preferences; setattr(helpers, 'scanner_preferences', scanner_preferences); exec(sys.argv.pop(1), scanner_preferences.__dict__); shell_preferences = types.ModuleType('helpers.shell_preferences'); sys.modules['helpers.shell_preferences'] = shell_preferences; setattr(helpers, 'shell_preferences', shell_preferences); exec(sys.argv.pop(1), shell_preferences.__dict__); crypttab_config = types.ModuleType('helpers.crypttab_config'); sys.modules['helpers.crypttab_config'] = crypttab_config; setattr(helpers, 'crypttab_config', crypttab_config); exec(sys.argv.pop(1), crypttab_config.__dict__); rclone_crypt = types.ModuleType('helpers.rclone_crypt'); sys.modules['helpers.rclone_crypt'] = rclone_crypt; setattr(helpers, 'rclone_crypt', rclone_crypt); exec(sys.argv.pop(1), rclone_crypt.__dict__); systemd_boot = types.ModuleType('helpers.systemd_boot'); sys.modules['helpers.systemd_boot'] = systemd_boot; setattr(helpers, 'systemd_boot', systemd_boot); exec(sys.argv.pop(1), systemd_boot.__dict__); backup_config = types.ModuleType('helpers.backup_config'); sys.modules['helpers.backup_config'] = backup_config; setattr(helpers, 'backup_config', backup_config); exec(sys.argv.pop(1), backup_config.__dict__); storage_health = types.ModuleType('helpers.storage_health'); sys.modules['helpers.storage_health'] = storage_health; setattr(helpers, 'storage_health', storage_health); exec(sys.argv.pop(1), storage_health.__dict__); borgmatic_config = types.ModuleType('helpers.borgmatic_config'); sys.modules['helpers.borgmatic_config'] = borgmatic_config; setattr(helpers, 'borgmatic_config', borgmatic_config); exec(sys.argv.pop(1), borgmatic_config.__dict__); storage_drift = types.ModuleType('helpers.storage_drift'); sys.modules['helpers.storage_drift'] = storage_drift; setattr(helpers, 'storage_drift', storage_drift); exec(sys.argv.pop(1), storage_drift.__dict__); systemd_settings = types.ModuleType('helpers.systemd_settings'); sys.modules['helpers.systemd_settings'] = systemd_settings; setattr(helpers, 'systemd_settings', systemd_settings); exec(sys.argv.pop(1), systemd_settings.__dict__); systemd_units = types.ModuleType('helpers.systemd_units'); sys.modules['helpers.systemd_units'] = systemd_units; setattr(helpers, 'systemd_units', systemd_units); exec(sys.argv.pop(1), systemd_units.__dict__); tlp_preferences = types.ModuleType('helpers.tlp_preferences'); sys.modules['helpers.tlp_preferences'] = tlp_preferences; setattr(helpers, 'tlp_preferences', tlp_preferences); exec(sys.argv.pop(1), tlp_preferences.__dict__); tmux_preferences = types.ModuleType('helpers.tmux_preferences'); sys.modules['helpers.tmux_preferences'] = tmux_preferences; setattr(helpers, 'tmux_preferences', tmux_preferences); exec(sys.argv.pop(1), tmux_preferences.__dict__); apt_repository = types.ModuleType('helpers.apt_repository'); sys.modules['helpers.apt_repository'] = apt_repository; setattr(helpers, 'apt_repository', apt_repository); exec(sys.argv.pop(1), apt_repository.__dict__); cron_config = types.ModuleType('helpers.cron_config'); sys.modules['helpers.cron_config'] = cron_config; setattr(helpers, 'cron_config', cron_config); exec(sys.argv.pop(1), cron_config.__dict__); ufw_config = types.ModuleType('helpers.ufw_config'); sys.modules['helpers.ufw_config'] = ufw_config; setattr(helpers, 'ufw_config', ufw_config); exec(sys.argv.pop(1), ufw_config.__dict__); syncthing_config = types.ModuleType('helpers.syncthing_config'); sys.modules['helpers.syncthing_config'] = syncthing_config; setattr(helpers, 'syncthing_config', syncthing_config); exec(sys.argv.pop(1), syncthing_config.__dict__); wireguard_config = types.ModuleType('helpers.wireguard_config'); sys.modules['helpers.wireguard_config'] = wireguard_config; setattr(helpers, 'wireguard_config', wireguard_config); exec(sys.argv.pop(1), wireguard_config.__dict__); docker_config = types.ModuleType('helpers.docker_config'); sys.modules['helpers.docker_config'] = docker_config; setattr(helpers, 'docker_config', docker_config); exec(sys.argv.pop(1), docker_config.__dict__); docker_service_config = types.ModuleType('helpers.docker_service_config'); sys.modules['helpers.docker_service_config'] = docker_service_config; setattr(helpers, 'docker_service_config', docker_service_config); exec(sys.argv.pop(1), docker_service_config.__dict__); docker_runtime_drift = types.ModuleType('helpers.docker_runtime_drift'); sys.modules['helpers.docker_runtime_drift'] = docker_runtime_drift; setattr(helpers, 'docker_runtime_drift', docker_runtime_drift); exec(sys.argv.pop(1), docker_runtime_drift.__dict__); docker_drift = types.ModuleType('helpers.docker_drift'); sys.modules['helpers.docker_drift'] = docker_drift; setattr(helpers, 'docker_drift', docker_drift); exec(sys.argv.pop(1), docker_drift.__dict__); failure_notifications = types.ModuleType('helpers.failure_notifications'); sys.modules['helpers.failure_notifications'] = failure_notifications; setattr(helpers, 'failure_notifications', failure_notifications); exec(sys.argv.pop(1), failure_notifications.__dict__); service_drift = types.ModuleType('helpers.service_drift'); sys.modules['helpers.service_drift'] = service_drift; setattr(helpers, 'service_drift', service_drift); exec(sys.argv.pop(1), service_drift.__dict__); samba_session = types.ModuleType('helpers.samba_session'); sys.modules['helpers.samba_session'] = samba_session; setattr(helpers, 'samba_session', samba_session); exec(sys.argv.pop(1), samba_session.__dict__); media_drift = types.ModuleType('helpers.media_drift'); sys.modules['helpers.media_drift'] = media_drift; setattr(helpers, 'media_drift', media_drift); exec(sys.argv.pop(1), media_drift.__dict__); mullvad_config = types.ModuleType('helpers.mullvad_config'); sys.modules['helpers.mullvad_config'] = mullvad_config; setattr(helpers, 'mullvad_config', mullvad_config); exec(sys.argv.pop(1), mullvad_config.__dict__); homepage_config = types.ModuleType('helpers.homepage_config'); sys.modules['helpers.homepage_config'] = homepage_config; setattr(helpers, 'homepage_config', homepage_config); exec(sys.argv.pop(1), homepage_config.__dict__); caddy_config = types.ModuleType('helpers.caddy_config'); sys.modules['helpers.caddy_config'] = caddy_config; setattr(helpers, 'caddy_config', caddy_config); exec(sys.argv.pop(1), caddy_config.__dict__); caddy_drift = types.ModuleType('helpers.caddy_drift'); sys.modules['helpers.caddy_drift'] = caddy_drift; setattr(helpers, 'caddy_drift', caddy_drift); exec(sys.argv.pop(1), caddy_drift.__dict__); application_drift = types.ModuleType('helpers.application_drift'); sys.modules['helpers.application_drift'] = application_drift; setattr(helpers, 'application_drift', application_drift); exec(sys.argv.pop(1), application_drift.__dict__); system_policy_drift = types.ModuleType('helpers.system_policy_drift'); sys.modules['helpers.system_policy_drift'] = system_policy_drift; setattr(helpers, 'system_policy_drift', system_policy_drift); exec(sys.argv.pop(1), system_policy_drift.__dict__); config_drift = types.ModuleType('helpers.config_drift'); sys.modules['helpers.config_drift'] = config_drift; setattr(helpers, 'config_drift', config_drift); exec(sys.argv.pop(1), config_drift.__dict__); exec(sys.argv.pop(1))",
        include_str!("../backend/manager_ai.py"),
        include_str!("../backend/manager_literals.py"),
        include_str!("../backend/manager_support.py"),
        include_str!("../backend/manager_edit.py"),
        include_str!("../backend/manager_knowledge.py"),
        include_str!("../backend/manager_grounding.py"),
        include_str!("../backend/manager_description.py"),
        include_str!("../../../helpers/fontconfig_preferences.py"),
        include_str!("../../../helpers/kdeconnect_preferences.py"),
        include_str!("../../../helpers/apt_periodic.py"),
        include_str!("../../../helpers/browser_resources.py"),
        include_str!("../../../helpers/cosmic_outputs.py"),
        include_str!("../../../helpers/cosmic_preferences.py"),
        include_str!("../../../helpers/cups_preferences.py"),
        include_str!("../../../helpers/desktop_preferences.py"),
        include_str!("../../../helpers/editor_profiles.py"),
        include_str!("../../../helpers/flatpak_config.py"),
        include_str!("../../../helpers/git_preferences.py"),
        include_str!("../../../helpers/github_repositories.py"),
        include_str!("../../../helpers/mount_config.py"),
        include_str!("../../../helpers/network_profiles.py"),
        include_str!("../../../helpers/portable_preferences.py"),
        include_str!("../../../helpers/scanner_preferences.py"),
        include_str!("../../../helpers/shell_preferences.py"),
        include_str!("../../../helpers/crypttab_config.py"),
        include_str!("../../../helpers/rclone_crypt.py"),
        include_str!("../../../helpers/systemd_boot.py"),
        include_str!("../../../helpers/backup_config.py"),
        include_str!("../../../helpers/storage_health.py"),
        include_str!("../../../helpers/borgmatic_config.py"),
        include_str!("../../../helpers/storage_drift.py"),
        include_str!("../../../helpers/systemd_settings.py"),
        include_str!("../../../helpers/systemd_units.py"),
        include_str!("../../../helpers/tlp_preferences.py"),
        include_str!("../../../helpers/tmux_preferences.py"),
        include_str!("../../../helpers/apt_repository.py"),
        include_str!("../../../helpers/cron_config.py"),
        include_str!("../../../helpers/ufw_config.py"),
        include_str!("../../../helpers/syncthing_config.py"),
        include_str!("../../../helpers/wireguard_config.py"),
        include_str!("../../../helpers/docker_config.py"),
        include_str!("../../../helpers/docker_service_config.py"),
        include_str!("../../../helpers/docker_runtime_drift.py"),
        include_str!("../../../helpers/docker_drift.py"),
        include_str!("../../../helpers/failure_notifications.py"),
        include_str!("../../../helpers/service_drift.py"),
        include_str!("../../../helpers/samba_session.py"),
        include_str!("../../../helpers/media_drift.py"),
        include_str!("../../../helpers/mullvad_config.py"),
        include_str!("../../../helpers/homepage_config.py"),
        include_str!("../../../helpers/caddy_config.py"),
        include_str!("../../../helpers/caddy_drift.py"),
        include_str!("../../../helpers/application_drift.py"),
        include_str!("../../../helpers/system_policy_drift.py"),
        include_str!("../../../helpers/config_drift.py"),
        include_str!("../backend/manager.py"),
    ]);
    command
}

pub fn handles(args: &[String]) -> bool {
    args.first().is_some_and(|action| {
        matches!(
            action.as_str(),
            "ai-setup-test"
                | "ai-setup-save"
                | "generate-description"
                | "project-advice"
                | "explain-deployment"
                | "describe-task"
        )
    })
}

struct Worker {
    child: Child,
    input: ChildStdin,
    output: BufReader<ChildStdout>,
}

impl Worker {
    fn start() -> Result<Self, String> {
        let mut command = backend_command();
        command
            .arg("--ai-worker")
            .arg(std::process::id().to_string())
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::null())
            .process_group(0)
            .kill_on_drop(true);
        let mut child = command.spawn().map_err(|error| error.to_string())?;
        let input = child.stdin.take().ok_or("AI worker input unavailable")?;
        let output = child.stdout.take().ok_or("AI worker output unavailable")?;
        Ok(Self {
            child,
            input,
            output: BufReader::new(output),
        })
    }

    async fn exchange(&mut self, payload: &Value) -> Result<Value, String> {
        let mut message = serde_json::to_vec(payload).map_err(|error| error.to_string())?;
        message.push(b'\n');
        self.input
            .write_all(&message)
            .await
            .map_err(|_| "Local AI worker disconnected".to_owned())?;
        self.input
            .flush()
            .await
            .map_err(|_| "Local AI worker disconnected".to_owned())?;
        let mut response = String::new();
        if self
            .output
            .read_line(&mut response)
            .await
            .map_err(|_| "Local AI worker disconnected".to_owned())?
            == 0
        {
            return Err("Local AI worker exited".into());
        }
        serde_json::from_str(&response).map_err(|_| "Invalid local AI worker response".into())
    }

    async fn stop(mut self) {
        if self.child.try_wait().ok().flatten().is_some() {
            return;
        }
        if let Some(pid) = self.child.id() {
            let group = format!("-{pid}");
            let _ = Command::new("/bin/kill")
                .args(["-TERM", "--", group.as_str()])
                .status()
                .await;
            if tokio::time::timeout(Duration::from_secs(4), self.child.wait())
                .await
                .is_err()
            {
                let _ = Command::new("/bin/kill")
                    .args(["-KILL", "--", group.as_str()])
                    .status()
                    .await;
                let _ = self.child.wait().await;
            }
        }
    }
}

pub async fn request(
    root: PathBuf,
    entries: [String; 2],
    args: Vec<String>,
    cancel: Option<oneshot::Receiver<()>>,
) -> Result<Value, String> {
    let payload = serde_json::json!({"root": root, "entries": entries, "args": args});
    let mut slot = WORKER.lock().await;
    if slot
        .as_mut()
        .is_some_and(|worker| worker.child.try_wait().ok().flatten().is_some())
    {
        *slot = None;
    }
    if slot.is_none() {
        *slot = Some(Worker::start()?);
    }
    let outcome = {
        let running = slot
            .as_mut()
            .ok_or("Local AI worker unavailable")?
            .exchange(&payload);
        tokio::pin!(running);
        if let Some(mut cancel) = cancel {
            tokio::select! {
                biased;
                result = &mut running => Some(result),
                result = &mut cancel => {
                    if result.is_ok() {
                        None
                    } else {
                        Some(running.await)
                    }
                }
            }
        } else {
            Some(running.await)
        }
    };
    match outcome {
        Some(Ok(response)) => {
            if let Some(error) = response["error"].as_str() {
                Err(error.into())
            } else {
                response
                    .get("value")
                    .cloned()
                    .ok_or_else(|| "Invalid local AI worker response".into())
            }
        }
        result => {
            if let Some(worker) = slot.take() {
                worker.stop().await;
            }
            match result {
                Some(Err(error)) => Err(error),
                _ => Err(
                    "Local AI operation cancelled. Completed descriptions remain cached.".into(),
                ),
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_explicit_ai_actions_use_the_persistent_worker() {
        for action in [
            "ai-setup-test",
            "ai-setup-save",
            "generate-description",
            "project-advice",
            "explain-deployment",
            "describe-task",
        ] {
            assert!(handles(&[action.into()]));
        }
        for action in [
            "settings-catalog",
            "catalog",
            "model-status",
            "run",
            "vault-edit",
        ] {
            assert!(!handles(&[action.into()]));
        }
        assert!(!handles(&[]));
    }
}
