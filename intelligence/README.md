# Nawari Intelligence development candidate

This independent module is an offline candidate for self-hosted engineering assistance. It does not run on `mon-grafana01`. Production activation, model download, and notification changes are outside this branch.

## Implemented

- A separate, digest-pinned Open WebUI/Ollama Compose candidate with an internal-only Docker network, a loopback-only WebUI listener, resource ceilings, and external AI connections disabled.
- An independent deterministic HA evidence classifier and bounded read-only Zabbix item adapter in the network platform. They do not activate triggers or notifications.

## Offline checks

```sh
PYTHONPATH=. python3.13 -m pytest -q intelligence/tests
docker compose --profile candidate -f intelligence/deploy/compose.yaml config --quiet
```

The Compose profile is deliberately opt-in. A successful config check is not permission to run it on production. Review [readiness](docs/readiness.md) and complete the release gate before starting any container.

## HA evidence contract

`classify_ha_group(evidence, now=..., max_age_seconds=120)` accepts a group ID, exactly two observed physical members for the active/standby case, each with `id`, `identity_verified`, `reachable`, `role`, `observed_at`, and `source`, plus `synchronized`, `service_available`, an aggregate `observed_at` and `source`. Only a trusted inventory adapter may set `identity_verified=True`; the Zabbix item adapter does not. An optional `virtual_ip` names a service endpoint and is never counted as a member. A sourced `previous_active` observation produces a separate `failover_event`; current `status` still reports health. Missing or stale sources yield `unknown`; no member evidence yields `uninstrumented`.

The contract covers active/standby pairs only. Member role observations must fall within a 30-second poll window by default. Other metrics use their trusted expected collection intervals, capped at one hour, to determine freshness. A `previous_active` object must include a member `id`, source, and fresh observation time before the current observations for a role change to count as failover. Switch stacks, active/active firewalls, WAN paths, and wireless SSO need separate vendor-specific adapters and role rules. Do not map simple ICMP reachability to HA readiness.
