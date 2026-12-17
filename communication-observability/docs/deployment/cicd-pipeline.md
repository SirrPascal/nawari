# Nawari delivery

The configured administrator initiates a production run on protected main. That dispatch authorizes only the selected component. There is no campaign signing or manual acceptance step. The server checks the run against GitHub, fetches the exact revision and rejects replays. Retain external organization protections. CI on a push or a pull request cannot activate services.

Use a clean checkout of the current GitHub main and an authenticated GitHub CLI or a protected GH_TOKEN with repository Actions write and contents read. The web alternative is **Actions → Nawari deployment → Run workflow** on main.

| Command | Effect |
|---|---|
| `make deploy` | Validate and activate Dubai polling and dashboards |
| `make deploy COMPONENT=core` | Build an immutable image and replace only an existing managed nawari-core |
| `make status` | Verify active release against running state |
| `make logs` | Show the last 30 deployment audit events in the run summary |
| `make rollback` | Restore the previous component state without rebuilding |

Use the same COMPONENT for rollback, status and logs. Each invocation displays the run URL and waits for its result. Deploy reruns all six CI jobs. A failed or skipped validation cannot publish a successful deployment. Each release updates only the selected component. No network migration, database reset, whole-stack restart, new privilege, active remediation, appliance write, notification or synthetic call is part of this interface.

The [one-time setup](github-runner-sync.md) must match the selected server. The copy under /opt/nawari can contain unrelated operator changes. Leave it untouched. Production monitoring uses managed definitions from main and active API state. A successful core release verifies the live image digest, revision label and container health. Both components keep their last known good record in /var/lib/nawari-deploy under a nonblocking server lock. Each failed verification starts scoped recovery. A failed recovery or interrupted run leaves pending.json and fails closed. Preserve the pending record, backups and audit trail. Reconcile identifiers and actual state before resuming. Never blindly remove pending state.

When a monitoring rollback removes a newly added link it disables the owned measurements before unlinking to retain history. It leaves the imported templates, disabled rows and dedicated folder in place. A fresh link after that recovery requires reconciliation of the retained rows. No destructive template clearing or automatic database downgrade is supported.

## Automated checks and limits

The receiver checks the current protected branch head, selected workflow, successful build and active job. The CLI supplies its expected revision to close the dispatch race. The workflow refuses a different checkout. The receiver checks existing container health, the existing primary SNMPv3 authPriv interface, two consecutive polling samples and a Grafana ICMP query before publishing. It rechecks the live query and each saved dashboard definition. The core helper can recover a missing container using the original protected Compose project and saved digest. Review the run summary for backend errors. A live browser walkthrough and broader device regressions remain part of first operational validation.

The receiver handles ongoing dashboard changes, verifies previously linked polling templates and prevents unrelated template updates. Changed template definitions need a tested upgrade and rollback path. The two current template hashes intentionally limit import scope in the shared group. The topology, receiver and privilege configuration are infrastructure changes. This workflow does not migrate the network database or update the network API or worker.
