# CI recovery and controlled release status — 3 December 2026

## Decision

**NO-GO for production activation.** This branch is a development candidate. No
production service, database, secret, alert route, or notification setting was
changed. `NAWARI_AUTO_SYNC_ENABLED` remains disabled. Staging a Git revision is
not operational acceptance of its components.

## Repository reconciliation

- Development checkout: `feat/ci-recovery`, isolated from the dirty original
  worktree. Base: `cb48b01`; the branch includes the existing runner setup and
  action-pin corrections. GitHub `main` was at `dd609a7` and the remote
  `chore/reconcile-nawari-layout` branch was 45 commits behind this candidate
  at the start of the review. Recheck these refs before the PR.
- The prior CI failures came from committed imports without their source files.
  Recovered 98 platform modules, 31 portal files, four Go collector files, 13
  platform regression tests, Zabbix community templates, an ICMP probe, and
  the service comparison helper from the existing development worktree. The
  original files were copied into the isolated checkout and left intact.
- The platform CI selection now collects its real tests. Tests relying on
  ignored Netdata runtime keys/certificates were rewritten to inspect committed
  templates and Compose isolation. The local pilot dashboard assertion was
  aligned with its canonical title, including the unconfigured Prometheus label.
- No Sentra repository was read or changed by the recovery branch. Two former
  unit tests had hardcoded paths into a developer's Sentra checkout; they now
  assert that Nawari runtime/deployment Python sources contain no such dependency.
- The [component manifest](../../deploy/component-manifest.json) inventories
  eleven components, source paths, dependencies, build/configuration needs,
  runtime services, health checks, deployment, rollback, and status. The
  [planner](../../scripts/deploy/plan_components.py) emits a deterministic,
  planning-only change set. Every component that owns a changed source is
  selected, and transitive dependencies are listed for health checks. Unknown
  paths fail closed; shared Compose changes require every component's review.
  It cannot activate a release.

### Residual local worktree inventory

The original development worktree still contains **787 untracked files absent
from this branch** after the CI-dependent sources were recovered. This includes
205 PNGs, 136 Markdown files, 125 JSON files, 107 Python files, 58 CSV files,
37 YAML files, and smaller groups of Go, shell, PowerShell, and generated
Windows binaries. Examples include a separate communications Windows collector,
additional endpoint packaging, dashboards, Zabbix provisioning, inventory
reports, screenshots, and test evidence. They were not bulk-added: several are
generated artifacts or belong to unfinished workstreams, and none has passed
the per-component provenance, secret, and acceptance review required here.
They remain preserved in the original worktree for a subsequent bounded audit.
Consequently this branch makes the **CI path reproducible** but does not yet
establish a single complete authoritative repository for every local workstream.

## CI root causes and corrections

| Job | Cause | Correction and local result |
| --- | --- | --- |
| Platform | Required tests and imported modules absent from Git | Recovered existing sources and tests; 133 collected, 2 optional lab skips on macOS. Linux result below. |
| Go collector | `collectorCredential` and Windows parsers absent | Recovered OS-specific implementations; unit, race, Linux AMD64, macOS ARM64, and Windows AMD64 builds passed locally. |
| Investigation portal | Imported pages/context/components absent | Recovered actual implementations; TypeScript and Vite production build passed. |
| Python unit/integration | Older branch and host-dependent tests | Python 3.13 CI selection passed locally; clean Linux result below. Loopback TCP/HTTP tests now start their own server. SQLite failure injection no longer depends on Unix permissions. |
| Static analysis | Existing Ruff backlog, mypy duplicate-module/type errors, and ShellCheck findings | Ruff format/check passed; `mypy --explicit-package-bases services/` passed on 160 source files. The deployment and backup scripts passed ShellCheck after the first candidate CI run exposed warnings. |

The earlier ten-failure GitHub run was on the older runner branch. The first
recovery [GitHub run](https://github.com/SirrPascal/nawari/actions/runs/47045850295)
passed five of six jobs; ShellCheck stopped static analysis. The next
[GitHub run](https://github.com/SirrPascal/nawari/actions/runs/47046201645)
passed all six jobs on `c0cd04e` before the final planner review correction.

## Validation evidence

| Gate | Result |
| --- | --- |
| Python 3.13 offline unit selection | 514 tests, 0 failures, 0 errors on macOS before the new artifact-integrity test; targeted test passed afterward. The GitHub job passed on `c0cd04e`. |
| Disposable Linux Python 3.13 container, read-only source mount | 514 collected, 0 failures, 0 errors, 2 environment skips. |
| Offline dashboard models | 24 passed. |
| Safe communication integration selection | 8 passed. |
| Platform selection | 133 collected: 0 failures, 5 environment skips in a disposable Linux container; 2 skips on macOS. |
| Go tests/race and three cross-build targets | Passed. |
| Portal `npm run build` | Passed; Vite reports a large bundle warning. |
| Ruff format/check and mypy | Passed. |
| Staging controller tests | 5 passed, including rejected traversal/escaping links and same-revision archive conflicts. |
| Component planner tests | 5 passed. |
| Compose configuration | Base, production overlay, and app overlay validated with temporary CI dummy secrets. |
| Dockerfile syntax, dashboard JSON | Passed; 67 Grafana JSON models parsed. |
| `pip-audit -r requirements.txt` | No known vulnerabilities reported on 3 December 2026. |
| Production gating script | Uncertified production profile failed closed in the offline check. |

The CI selection deliberately excludes live/physical commissioning suites.
They must run only in their approved environment; this report does not claim
their acceptance. The final planner correction and any PR merge still require
successful GitHub checks on the final head revision.

## Runner and controller security review

- Read-only check on `mon-grafana01` found the runner service `active` as
  `gh-runner`; its account is not in the Docker group. The installed staging
  executable is root-owned mode `0750`; the sudoers file is root-owned mode
  `0440`. An unprivileged user cannot read their contents. `/opt/nawari` was
  still at `25bf5b5` with 34 status entries (16 modified plus 18 untracked),
  so deployment into it would violate the review gate.
- `sync-server.yml` uses a self-hosted runner only after successful CI on a
  same-repository `main` push, with a disabled-by-default repository variable,
  `contents: read`, a production-sync environment, and non-canceling
  concurrency. It does not check out or execute PR code on the server.
- The root-owned controller independently fetches the approved GitHub origin,
  checks that the exact SHA belongs to `main`, uses a lock, hashes the archive,
  rejects traversal and escaping links, and stages under a revision directory.
  The release manifest records `activation: not applied`. Its existing server
  smoke test staged `dd609a7` without service changes. The controller and
  sudoers were not reinstalled in this recovery.
- The separate legacy `install_runner_hardening.sh` and manual `deploy.yml`
  concern core-only activation. They do not provide audited component-aware
  deployment and must not be used to claim this branch is production-ready.
- Static secret scans and Git diff checks found no committed production key or
  private key. CI-only Compose placeholders are generated at runtime and
  removed at job exit. A broader secrets/permissions review remains required
  for any new component activator.

## Release and rollback procedure

1. Merge only after the GitHub-hosted CI checks and code review pass. Keep
   automatic sync and all notification holds disabled.
2. Reconcile the server's dirty `/opt/nawari` checkout and record image digests,
   schema revision, mount ownership, ingestion baseline, and protected state.
3. Run the planner against the approved base/target. Investigate every
   `unmapped_paths` entry and every review-only change. Obtain backups and an
   isolated restore result for every affected persistent component.
4. Stage the immutable approved `main` SHA using the restricted controller.
   Compare its recorded archive SHA-256 and representative files with Git.
   Staging must not restart services.
5. For each component, prepare a bounded deployment and rollback delta from
   the manifest. Review database compatibility, listener/TLS changes, image
   digests, native Zabbix/Grafana provisioning ownership, and abort conditions
   in the [production review gate](../../../network%20observability/docs/production-deployment-review-gate.md).
6. Activate only under explicit production approval. Validate source identity,
   timestamps, units, freshness, missing data, ingestion continuity, and
   browser/API paths. On failure, restore the prior image/config/artifact and
   verify ingestion. Database rollback requires a tested restore or reviewed
   forward repair; an image rollback alone is insufficient.

An offline rollback of running services was intentionally not simulated:
there is no approved component activator or tested persistent-state restore in
this branch. That remains a production-readiness blocker, not a test pass.

## Remaining blockers

- Green GitHub Actions run and pull request review on the final head revision.
- Reconciliation of the dirty production checkout and provisioned assets.
- Classification and bounded integration of the 787 residual untracked local
  files, particularly source, tests, dashboards, and monitoring configuration.
- Audited component activator with per-component backups, health checks,
  concurrency protection, and restore/rollback evidence.
- Explicit approval before enabling sync or any production activation.

## Future Nawari Intelligence boundary

Reserve a separate compute host for self-hosted Ollama and an open-weight
tool-calling model. A Python orchestrator would call a restricted Zabbix MCP
service through read-only methods, attach source IDs and observation times to
every answer, and write internal audit events for requests, tool calls, and
evidence references. Any remediation command requires a human review path
outside that read-only service. This is an architecture boundary only: no
AI/MCP runtime, credentials, network listener, or inference load is introduced
by this recovery branch.

## Review notes

- **Standards:** No documented coding-standard breach found in the two-axis
  review. The recovered `enterprise_email.py` and `EndpointDetailPage.tsx`
  remain large, mixed-responsibility modules; refactoring is deferred until
  baseline acceptance to avoid changing behavior during CI recovery.
- **Specification:** The review found that a longest-prefix planner could omit
  owners of shared runtime artifacts. The planner now selects every matching
  owner and reports transitive dependencies. Component activation and tested
  persistent-state rollback remain open requirements, so the production
  decision stays NO-GO.
