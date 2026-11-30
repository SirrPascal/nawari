# Nawari network observability

Nawari is the unified visibility, service-impact and investigation layer. Zabbix owns active monitoring; Netdata supplies passive resources and supported RUM; Asterisk/AVTEST owns controlled call execution. Nawari retrieves and correlates their evidence.

Start with the [current architecture](docs/enterprise-architecture.md), [ownership consolidation register](docs/ownership-consolidation/README.md), [verification results and limits](docs/ownership-consolidation/verification.md), and [complete baseline page audit](docs/page-audit-2026-11-17/complete-page-inventory.md).

The application is under `platform/nawari` and `platform/web`. The Netdata companion under `collectors/nawari` is passive-only from 0.6.0; the currently installed development package is 0.6.1. Active extensions belong under [monitoring/zabbix](monitoring/zabbix/README.md). The [TLS syslog pilot](monitoring/log-ingestion/README.md) owns buffered intake before Loki.

Authenticated local development uses Nawari 18878, Zabbix source API 18874, PostgreSQL and the existing Grafana stores. Credentials remain in private runtime files. Corporate deployment on the supplied SSH server was not accessible. Do not interpret local fixtures or prepared deployment artifacts as enterprise activation.

Run Python checks with the project virtual environment and `PYTHONPATH=platform`; build the frontend with `npm run build --prefix platform/web`; run companion checks from `collectors/nawari` with `go test ./...`. The current source execution and log runbooks describe configuration and repeatable verification.

Older dated evidence and milestone documents are retained as history. Instructions that activate Nawari or Netdata synthetic probing are superseded by the current ownership architecture. `platform/run_ui.py` is a compatibility wrapper for authenticated serving and does not seed an enterprise demo.

The current [endpoint telemetry rebuild](docs/endpoint-rebuild/README.md) defines 155 metric requirements, native Zabbix coverage, per-device source lineage, corrected endpoint views and the development universal Windows installer. Native Zabbix is the new endpoint resource baseline; functioning Netdata remains until parity is verified. Windows signing and real x64/ARM64 acceptance remain incomplete.
