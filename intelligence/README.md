# Nawari Intelligence development candidate

This independent module is an offline candidate for self-hosted engineering assistance. It does not run on `mon-grafana01`. Production activation, model download, and notification changes are outside this branch.

## Implemented

- A separate, digest-pinned Open WebUI/Ollama Compose candidate with an internal-only Docker network, a loopback-only WebUI listener, resource ceilings, and external AI connections disabled.
- A deterministic HA evidence classifier. It returns `healthy`, `degraded`, `critical`, `failover`, `unknown`, or `uninstrumented` from supplied, source-identified observations. It does not fetch Zabbix data or create triggers.

## Offline checks

```sh
PYTHONPATH=. python3.13 -m pytest -q intelligence/tests
docker compose --profile candidate -f intelligence/deploy/compose.yaml config --quiet
```

The Compose profile is deliberately opt-in. A successful config check is not permission to run it on production. Review [readiness](docs/readiness.md) and complete the release gate before starting any container.

## HA evidence contract

`classify_ha_group(evidence, now=..., max_age_seconds=120)` accepts a group ID, exactly two observed physical members for the active/standby case, each with `id`, `reachable`, `role`, `observed_at`, and `source`, plus `synchronized`, `service_available`, an aggregate `observed_at` and `source`. An optional `virtual_ip` names a service endpoint and is never counted as a member. A `previous_active` observation permits a `failover` result when the active role changes. Missing or stale sources yield `unknown`; no member evidence yields `uninstrumented`.

The contract covers active/standby pairs only. Current member and aggregate observations must fall within a 30-second poll window by default. A `previous_active` object must include a member `id`, source, and fresh observation time before the current observations for a role change to count as failover. Switch stacks, active/active firewalls, WAN paths, and wireless SSO need separate vendor-specific adapters and role rules. Do not map simple ICMP reachability to HA readiness.
