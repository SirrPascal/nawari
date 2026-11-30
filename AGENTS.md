# Nawari engineering

Use the [project index](README.md) to locate the affected workstream. Read only the relevant architecture and tests.

- Communications starts at the [hub daemon](communication-observability/services/hub_daemon.py). Use its [local development guide](communication-observability/docs/deployment/local-development.md) for Zabbix, Grafana, and gateway work.
- Network starts at the [platform CLI](network%20observability/platform/nawari/__main__.py). Use the [network architecture](network%20observability/docs/enterprise-architecture.md) and [local development guide](network%20observability/docs/local-development.md) for the API, React portal, worker, and Go companion.
- Use the [root CI workflow](.github/workflows/ci.yml) to identify automated checks. Check whether a test writes to external services before running it. Production operations require explicit authorization and follow the [deployment review gate](network%20observability/docs/production-deployment-review-gate.md).

## Working loop

1. Inspect affected entry points, callers, tests, and Git state. Verify what a clean checkout contains before using local results as release evidence.
2. Scope one testable vertical slice. Extend existing modules and keep callers and existing data compatible unless the task changes their contract.
3. For behavior changes, capture the expected behavior in a focused failing test. Implement the slice, run the targeted checks, and review the diff against both the acceptance criteria and repository conventions.
4. For telemetry, trace source identity, units, observation time, freshness, and missing data through the normal API and UI path. Base operational claims on dated evidence for the relevant environment and revision.
5. Close with the change, relevant files, validation, and remaining decisions. Use **Task**, **Context**, and **Output** for reusable prompts.

## Development and server deployment workflow

Every ticket that affects deployed components or monitoring configurations requires two distinct completion states:

- **Functionally complete:** The source slice passes unit tests, integration tests, static analysis, and code review in an isolated development checkout (`/tmp/nawari-clean-verify`).
- **Operationally accepted:** The approved release is deployed to the target server environment (`/opt/nawari` or target monitoring host), verified against actual server telemetry paths, and confirmed without ingestion disruption or regression.

The server remains the operational source of evidence, while Git remains the source of truth for application code and managed configuration.

### Server integration protocol

For every ticket touching running services (Zabbix, Grafana, PostgreSQL, Netdata, Vector, Alloy, Loki, Mimir, Tempo, Asterisk, or Nawari services):

1. **Inspect:** Record the running environment (container IDs, image digests, schema migration revision, volume mounts, active ingestion pipelines, and uncommitted changes). Distinguish pre-existing issues from release changes.
2. **Build (Dev):** Make minimal vertical-slice changes on the development branch using Matt Pocock's skills (`/tdd`, `/implement`).
3. **Verify (Dev):** Execute CI tests, regression suites, and two-axis code review (`/code-review` for Standards & Spec).
4. **Prepare Release:** Build immutable artifacts, check migration/database compatibility, back up affected persistent state, and document rollback steps.
5. **Deploy (Authorized):** Production and server mutations require explicit deployment authorization following the deployment review gate (`network observability/docs/production-deployment-review-gate.md`).
6. **Validate Telemetry Chain:**
   ```
   Source (Device / Probe) → Collector (SNMP / Agent / Netdata / Syslog) → Processing (Vector / Alloy) → Storage (PostgreSQL / Loki / Mimir / Tempo) → API (Nawari) → UI (Grafana / Portal)
   ```
   Verify source identity, observation timestamps, numeric values, units, freshness, missing data, and error handling on actual server data. Never claim operational completion solely from passing unit tests or static dashboard rendering.
7. **Preserve Data & Storage:** Do not remove or recreate persistent Docker volumes, overwrite server credentials, or execute destructive database drops during deployment.

## Agent skills

- [Issue tracker and status vocabulary](docs/agents/issue-tracker.md) for local specs and tickets.
- [Domain docs](docs/agents/domain.md) for shared terminology and architecture decisions.
- Use the [project skills](.agents/skills) as needed. The copies come from [Matt Pocock's skills at `abeeaf9`](https://github.com/mattpocock/skills/tree/abeeaf95660ba9e8b7c753eb38f441ca707a8823). Use separate review passes and add reviewers only when the scope warrants delegation.
- Keep commits, external publication, and production operations within the user's authorized scope.

## Model, reasoning, and context efficiency

Minimize unnecessary model usage without weakening correctness, security, testing, review,
or operational evidence.

### Model selection

- Use GPT-6.2 Sol with medium reasoning as the default for implementation, TDD, integrations,
  and routine debugging.
- Use GPT-6.1 Terra with low or medium reasoning for established patterns, dashboard JSON,
  configuration changes, straightforward documentation, and browser inspection.
- Use GPT-6 Luna with low reasoning for bounded inventories, extraction, formatting, Git
  summaries, and concise progress updates.
- Reserve GPT-6.2 Astra with medium or high reasoning for architecture, difficult cross-service
  diagnosis, significant security concerns, production readiness, and final milestone review.
- Use the closest available equivalent when a named model is unavailable. Do not claim to
  switch models when the execution environment cannot do so.

Start with the lowest-cost model and reasoning effort that can reliably complete the task.
Escalate when the task is materially high-risk, architectural, or remains unresolved after a
well-constructed feedback loop. Reserve extra-high effort for exceptional complexity.

### Context management

- Load only the architecture, entry points, tests, evidence, and instructions relevant to the
  current vertical slice.
- Prefer targeted searches and bounded output over full repository scans and complete logs.
- Reference authoritative repository requirements instead of repeatedly reproducing large
  prompts.
- Reuse dated implementation evidence; repeat discovery or validation only when the revision,
  environment, or acceptance question has changed.
- Maintain concise progress and handoff documents at existing documentation locations. Start a
  fresh session at a committed milestone or independent-slice boundary when practical.

### Testing, skills, and delegation

- Use focused red/green tests during implementation and broader regression suites at milestone
  and release boundaries.
- Load only the Matt Pocock skills relevant to the current task. Do not restart requirements
  discovery when the repository already settles the decision.
- When model-specific delegation is supported, give economical models routine, deterministic,
  non-overlapping work and reserve stronger models for architecture and review.
- Never reduce telemetry accuracy, security controls, clean-checkout verification, code review,
  rollback safety, or production acceptance evidence to save tokens.

### Reporting

Keep reports concise and evidence-backed: completed behavior, relevant tests, commits, remaining
blockers, and production readiness. Avoid arbitrary completion percentages and do not combine
overlapping test counts.
