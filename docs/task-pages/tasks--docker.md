# Docker

<small>Task module: `tasks/docker.py` · Area: System and optional features</small>

## Purpose and behavior

`tasks/docker.py` and `tasks/docker_container.py` — `docker` — Installs Docker, defines the shared Compose/systemd deployment helper, and dispatches configured container services, including Nextcloud with ONLYOFFICE.

Docker — tasks/docker.py, tasks/docker_container.py — docker is truthy. — Installs/configures Docker and dispatches Compose services. Persistent data uses host bind mounts below the configured home directory's .docker/.

tasks/docker.py — Docker installation and shared Compose/systemd deployment helper.

tasks/docker.py — Shared Docker installation and Compose helper.

## Enablement

See the inclusion condition in the deployment [task reference](../tasks.md) and [feature reference](../feature-reference.md). Full deployments and focused task selections can differ; direct module execution may bypass orchestration checks.

## Configuration

Use host/group data rather than editing task code. The exact keys, gates and defaults are listed in the [Task reference](../tasks.md) and [feature reference](../feature-reference.md).

- Keep options in the applicable host/group data file and retain the documented defaults unless intentionally overriding them.
- Every example group-data option must have an inline explanation.
- Use `pyinfra inventory.py deploy.py --dry --diff` to preview the full deployment; focused runs must still respect the documented gates and shared dependencies.

## Secrets

No task-specific secret field is explicitly identified in the matching task-reference entry. If the task requires authentication indirectly, keep credentials in the encrypted vault; see [Secrets management](../secrets.md).

## Helpers, templates and assets

Shared initialization and orchestration are handled by [`deploy.py`](https://github.com/gpkvt/pyinfra-toolkit/blob/main/deploy.py) and [`common.py`](https://github.com/gpkvt/pyinfra-toolkit/blob/main/common.py). Review the module and referenced templates/files for any task-specific helpers.

- Static task assets and templates are under `files/` and `templates/`; use the actual paths referenced by the module as the source of truth.
- Repository maintenance/sync helpers live under `scripts/`; deployed user utilities live under `files/scripts/`.

## Idempotency and safety

The task is intended to reconcile desired host state without unnecessary changes. Review its operations and conditions before deployment, preserve existing user data and credentials, and use dry-run output to check planned changes. For Docker tasks, persistent application state uses host bind mounts under `{{ homedir }}/.docker/<service>/`; service retirement must preserve data and unrelated containers.

## Related documentation

- [Task reference](../tasks.md) and [feature reference](../feature-reference.md)
- [Configuration guide](../configuration.md)
- [Secrets management](../secrets.md)
- [Task overview](../tasks-overview.md)
- [Task pages index](index.md)


## Implementation details

### Module documentation

Install Docker and deploy configured Docker services using pyinfra.

This module installs Docker Engine, configures the user's Docker directory,
and provides a reusable deployment function for managing Docker Compose
services and their corresponding user-level systemd units.

Configuration:
    docker (dict): Docker service configuration retrieved from
        host.data.docker. Defaults to an empty dictionary.

    username (str): User who owns Docker configuration files and
        directories. Defaults to "root".

    usergroup (str): Group that owns Docker configuration files and
        directories. Defaults to "root".

    homedir (str): Home directory of the configured user.
        Defined globally in the main deployment configuration.

Deployments:

    deploy_docker_service(
        service,
        description,
        homedir,
        username="root",
        usergroup="root",
        restart_if=None,
        private_env=None,
        **template_vars,
    )

    Deploys a Docker Compose service and its user-level systemd unit.

    Parameters:
        service (str): Service name. Used to determine template locations,
            destination paths, and systemd service names.

        description (str): Description assigned to the systemd unit.

        homedir (str): Home directory used for service configuration files.

        username (str): Owner of deployed files and directories.
            Defaults to "root".

        usergroup (str): Group ownership of deployed files and directories.
            Defaults to "root".

        private_env (dict): Optional secret environment variables written to
            a mode-0600 project .env file and included in restart detection.
        **template_vars: Non-secret variables passed to the Docker Compose
            Jinja2 template. The homedir variable is passed automatically.

    Operations:
        1. Create the service-specific Docker configuration directory at
           ~/.docker/<service>/.

        2. Upload optional private environment variables to a mode-0600
           .env file without exposing values in Compose template diffs.

        3. Generate the Docker Compose configuration from
           templates/docker/<service>/docker-compose.yml.j2
           and deploy it to ~/.docker/<service>/docker-compose.yml.

        4. Generate the user-level systemd unit from
           templates/docker/systemd.service.j2
           and deploy it to
           ~/.config/systemd/user/<service>.service.

        5. Reload the user systemd daemon and enable the service when
           the systemd unit file changes.

        6. Restart the service when the Docker Compose configuration,
           systemd unit file, or an additional restart trigger changes.

    File permissions:
        - Docker configuration directory: 0750.
        - Docker Compose configuration: 0640.
        - Private environment file (when configured): 0600.
        - Systemd service unit: 0644.

    Service management:
        Services are managed through the configured user's systemd
        instance without sudo:

            systemctl --user daemon-reload
            systemctl --user enable <service>
            systemctl --user restart <service>

Docker installation:
    Installs the following packages using sudo:
        - docker-ce
        - docker-ce-cli
        - docker-ce-rootless-extras

Docker directory:
    Creates ~/.docker/ with the configured user and group ownership
    and permissions set to 0750.

Conditional service deployments:
    Additional service-specific deployment modules are included when
    their respective keys are present in host.data.docker:

        - miniflux: tasks/docker/miniflux.py
        - timetagger: tasks/docker/timetagger.py
        - wallabag: tasks/docker/wallabag.py
        - vaultwarden: tasks/docker/vaultwarden.py

Notes:
    - Docker Compose and systemd configurations are generated using
      Jinja2 templates.
    - Service credentials should be supplied through encrypted secrets
      and written to private project .env files, never Compose templates.
    - Systemd operations run without sudo and manage the user's
      systemd instance.
    - Unchanged configuration files do not trigger unnecessary
      systemd reloads or service restarts.
    - Changes to the systemd unit trigger daemon-reload, enable,
      and restart.
    - Changes to the Docker Compose configuration or private
      environment file trigger a service restart.
    - Service-specific operations can be supplied as additional
      restart triggers through restart_if.
    - Registry image digests are checked before pulling updates.

### Configuration consumed by this task

- Task configuration is read from the loaded host/group data and any vault values explicitly referenced by this module. Defaults and gates are the ones in the implementation; unset optional values remain disabled or use their declared fallback.
- [Inspect the actual configuration reads and defaults in `tasks/docker.py`](https://github.com/gpkvt/pyinfra-toolkit/blob/main/tasks/docker.py). Do not place credentials in plaintext inventory; values read from `secrets` belong in the encrypted vault.

### Operations, helpers and assets

This module's operation flow, imported helpers, templates and file assets are defined by its source. Review those concrete imports and operation names before a focused deployment; preview with `pyinfra inventory.py deploy.py --dry --diff` to see which operations and conditions apply.
