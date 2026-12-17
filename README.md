# Nawari

Use the [one-time setup](communication-observability/docs/deployment/github-runner-sync.md) and [delivery runbook](communication-observability/docs/deployment/cicd-pipeline.md) for `make deploy`, `make status`, `make logs` and `make rollback`. The default component is [Dubai PABX monitoring](communication-observability/docs/operations/dubai-pabx.md). The opt-in core application uses a separate immutable image.

The communications entry point is [hub_daemon.py](communication-observability/services/hub_daemon.py). The network entry point is the [platform CLI](network%20observability/platform/nawari/__main__.py). See [CI](.github/workflows/ci.yml) and the [production workflow](.github/workflows/deploy.yml).
