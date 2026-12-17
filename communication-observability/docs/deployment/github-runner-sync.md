# One-time deployment setup

Use a trusted copy of this release. Platform access, sudo installation and initial administrator credentials are one-time privileged work. Never send tokens in chat, workflow arguments or logs. Use only a runner restricted to the trusted deployment workflow on protected main. Avoid executing untrusted pull requests on a production runner. If repository settings cannot enforce that isolation, use a dedicated private deployment repository and runner.

1. Configure the repository variable NAWARI_ADMIN and the server target administrator with the deployment administrator’s GitHub login. Protect main and the production environment. Preserve externally required protections. Assign the existing Nawari-specific runner the label nawari-production. The workflow uses the short-lived GitHub token for Actions and contents reads. Allow packages write only in the build job. The core path needs server pull access to the private image if applicable.
2. On mon-grafana01, from communication-observability, run `sudo bash scripts/deploy/install.sh` once. This installs one locked deployment identity and a root-owned, fixed command wrapper. The runner receives no shell, API secrets or Docker membership. Retire the old staging sudo rule after verifying its owner. Keep past signed records, registry and audit history untouched. Changes to this privileged receiver require a separate trusted installation.
3. Create /etc/nawari-deploy/target.json from deploy/target.example.json with the real repository, administrator, addresses, host, interface and Zabbix and Loki datasource UIDs. Install the verified TLS chain as ca.pem. Deliver grafana.token and zabbix.token through the server secret store. Each file must be a regular root-owned file with group nawari-deploy and mode 0640. The tokens are reusable backend credentials for the same deployment identity. Do not use the broad administrator account for delivery.
4. Give the Grafana identity Viewer plus Edit only on **Voice & Communications → Dubai PABX**. Create that child once with UID nawari-dubai-pabx under nawari-folder-voice-comms. Keep the parent read-only and verify the existing Zabbix and Loki bindings. No parent permissions are changed by deployment.
5. Restrict the Zabbix identity to a GUI-disabled group, Admin-type custom API role, API allowlist, and read-write only on the Grandstream group and Templates/Network devices. The latter is shared. The adapter accepts only the two tested template payloads and uses create-only imports. Do not grant this role without authorization for the shared template group. Allow host.get, hostgroup.get, item.get, discoveryrule.get, trigger.get, history.get, template.get, host.massadd, host.massremove, configuration.import, item.update and discoveryrule.update. No token generation or template deletion by the executor.
6. Optional core updates require an existing digest-pinned healthy nawari-core with the OCI revision label. Supply a trusted existing Compose definition under /etc/nawari-deploy/core/compose.yaml using image `${NAWARI_DEPLOY_IMAGE}`, a project file containing its Compose project name, and a repository file containing its exact lower-case GHCR image path. The directory is root-only mode 0700. Do not point this at network-core or any shared database. Unsupported migrations remain separate.

The receiver checks the actor, triggering actor, current main SHA, active job, exact operation and successful build over HTTPS. A fresh run is required for a retry. Inspect the Actions summary for sanitized audit data. Initial monitoring publication waits up to 15 minutes per new template for two fresh samples. Investigate collection failures on the server before retrying.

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
