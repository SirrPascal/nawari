# Nawari Intelligence development candidate

This independent module is an offline candidate for self-hosted engineering assistance. It does not run on `mon-grafana01`. Production activation, model download, and notification changes are outside this branch.

## Implemented

- A separate, digest-pinned Open WebUI/Ollama Compose candidate with an internal-only Docker network, a loopback-only WebUI listener, resource ceilings, and external AI connections disabled.
- An independent deterministic HA evidence classifier and bounded read-only Zabbix item adapter in the network platform. They do not activate triggers or notifications.

## Offline checks

```sh
PYTHONPATH=. python3.13 -m pytest -q intelligence/tests 'network observability/tests/test_ha_assurance.py' 'network observability/tests/test_ha_zabbix.py'
docker compose --profile candidate -f intelligence/deploy/compose.yaml config --quiet
```

The Compose profile is deliberately opt-in. A successful config check is not permission to run it on production. Review [readiness](docs/readiness.md) and complete the release gate before starting any container.

## HA evidence contract

`classify_ha_group(evidence, now=..., verified_member_ids=..., freshness_policy=...)` accepts a group ID, exactly two observed physical members for the active/standby case, each with `id`, `reachable`, `role`, `observed_at`, and `source`, plus `synchronized`, `service_available`, an aggregate `observed_at` and `source`. A separate inventory verifier must supply the approved physical member IDs; device-supplied flags cannot assert identity. The freshness policy is keyed by trusted source ID and is not read from the evidence payload. An optional `virtual_ip` names a service endpoint and is never counted as a member. A sourced `previous_active` observation produces a separate `failover_event`; current `status` and `service_status`/`redundancy_status` report present health. Old or invalid failover history cannot make fresh current health unknown. Missing or stale current sources yield `unknown`; no member evidence yields `uninstrumented`.

The contract covers active/standby pairs only. Member role observations must fall within a 30-second poll window by default. Other metrics use trusted expected collection intervals up to one hour to determine freshness. `verified_physical_member_ids` checks canonical inventory bindings and distinct hardware serials. Without these records, health remains unknown. Switch stacks, active/active firewalls, WAN paths, and wireless SSO need separate vendor-specific adapters and role rules. Do not map simple ICMP reachability to HA readiness.
