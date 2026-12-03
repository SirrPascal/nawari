# GitHub runner and automatic server source synchronization

The `sync-server.yml` workflow stages **all tracked repository source** from a
successful `main` push CI run on `mon-grafana01`. The root-owned controller
fetches `main` from GitHub and verifies the exact CI commit is an ancestor. It
preserves safe relative symlinks and records its archive checksum in
`/var/lib/nawari-ci/releases/<40-character-commit>/.nawari-release.json`. It does not
replace `/opt/nawari` or change running services. This distinction matters:
Grafana provisioning, Zabbix API configuration, database migrations, container
images, and secret files each need a verified component release procedure.

## One-time host setup

Complete the read-only host inventory and the production deployment review
gate before enabling any service activation. Confirm that the host has sufficient
disk space for versioned source archives and that `/opt/nawari` is backed up.

1. The existing repository runner is registered as `mon-grafana01-nawari` in
   `/opt/actions-runner` under the dedicated `gh-runner` account. It must be
   installed as a service using its existing `svc.sh`. Confirm the GitHub runner
   page shows it online. Do not add `gh-runner` to the `docker` group.
2. From an audited server checkout of the intended revision, install only the
   root-owned staging controller and validate its separate sudoers rule:

   ```bash
   sudo bash communication-observability/scripts/deploy/install_stage_release.sh
   sudo visudo -cf /etc/sudoers.d/nawari-stage-release
   sudo -u gh-runner sudo -n -l
   ```

3. Set repository variable `NAWARI_AUTO_SYNC_ENABLED=true` only after the
   runner is online and the restricted controller is installed. Protect `main`
   with required CI checks and reviews. The `production-sync` GitHub environment
   can restrict deployments to `main`.
4. Merge a harmless tracked source change to `main`; check that CI succeeds,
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

## Commissioning evidence — 3 December 2026 (EAT)

- `mon-grafana01` has a repository-scoped Nawari runner at `/opt/actions-runner`,
  running as `gh-runner` without Docker group membership. Its systemd service
  is active and its listener log reports `Listening for Jobs`.
- The root-owned staging controller and sudoers drop-in were installed. An
  invocation as `gh-runner` staged GitHub `main` commit
  `dd609a7cce074915b774959eee8197d88bfb7b09` under
  `/var/lib/nawari-ci/releases/` without changing running services.
- The existing `/opt/nawari` checkout was at `25bf5b5` with uncommitted server
  changes. The controller does not overwrite that checkout.
- The first CI run failed during job setup because five action references had
  incorrect pinned SHAs. After correcting those, the [second CI run](https://github.com/SirrPascal/nawari/actions/runs/47036870381)
  reached tests but still failed: Go collector build, frontend build, network
  test path, formatting, and 10 unit tests. The security job passed.
- GitHub `main` remains at `dd609a7`; the modern workflow is on the integration
  branch. The automatic sync switch has not been enabled or tested on a `main`
  push. Production-wide notifications remain on hold.
