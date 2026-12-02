# GitHub runner and automatic server source synchronization

The `sync-server.yml` workflow stages **all tracked repository source** from a
successful `main` push CI run on `mon-grafana01`. It uses the exact CI commit,
preserves safe relative symlinks, and records its archive checksum in
`/opt/nawari/releases/<40-character-commit>/.nawari-release.json`. It does not
replace `/opt/nawari` or change running services. This distinction matters:
Grafana provisioning, Zabbix API configuration, database migrations, container
images, and secret files each need a verified component release procedure.

## One-time host setup

Complete the read-only host inventory and the production deployment review
gate before enabling any service activation. Confirm that the host has sufficient
disk space for versioned source archives and that `/opt/nawari` is backed up.

1. In GitHub repository **Settings → Actions → Runners → New self-hosted runner**,
   select Linux x64. Use GitHub's current download, checksum, and registration
   commands. The short-lived registration token stays on the server. Register
   under a dedicated `nawari-runner` service account in
   `/home/nawari-runner/actions-runner`, with label `nawari-prod`. Do not add
   the account to the `docker` group.
2. Install the runner service using the generated `svc.sh` under that account.
   Confirm the GitHub runner page shows it online and its work temporary path is
   `/home/nawari-runner/actions-runner/_work/_temp`. This exact path is restricted
   in sudoers.
3. From an audited server checkout of the intended revision, install only the
   root-owned staging controller and validate its separate sudoers rule:

   ```bash
   sudo bash communication-observability/scripts/deploy/install_stage_release.sh
   sudo visudo -cf /etc/sudoers.d/nawari-stage-release
   sudo -u nawari-runner sudo -n -l
   ```

4. Set repository variable `NAWARI_AUTO_SYNC_ENABLED=true` only after the
   runner is online and the restricted controller is installed. Protect `main`
   with required CI checks and reviews. The `production-sync` GitHub environment
   can restrict deployments to `main`.
5. Merge a harmless tracked source change to `main`; check that CI succeeds,
   the sync workflow succeeds, and the new manifest contains the exact commit
   and checksum. Compare a few staged files with the Git revision. Confirm
   Zabbix, Grafana, and data ingestion remain unchanged.

## Scope and recovery

The repository variable defaults to disabled. A failed CI run, non-`main`
push, pull request, or missing runner does not stage a release. To stop future
syncs, set `NAWARI_AUTO_SYNC_ENABLED=false` and stop the runner service if
needed. A staged release is immutable; retain it for audit and remove it only
under the server retention procedure. It has no service rollback requirement
because staging does not activate components.

The existing manual `deploy.yml` still applies only the `nawari-core` image.
Do not interpret a successful source sync as operational acceptance of any
component. The service activation workflow must be built against the actual
server mounts, ownership, backup and restore evidence, and component-specific
health checks before it can be enabled automatically.
