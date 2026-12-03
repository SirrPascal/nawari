# Nawari Intelligence development candidate

This independent module is an offline candidate for self-hosted engineering assistance. It does not run on `mon-grafana01`. Production activation, model download, and notification changes are outside this branch.

## Implemented

- A separate, digest-pinned Open WebUI/Ollama Compose candidate with an internal-only Docker network, a loopback-only WebUI listener, resource ceilings, and external AI connections disabled.
- A persistent, private Open WebUI signing key inside its dedicated data volume; startup applies `umask 077` before generating it.
- A disabled official Zabbix 8 MCP overlay with a narrow read-only tool policy, a pre-activation inventory check, and per-user token guidance. It has not been connected to live Zabbix.
- A session-principal-bound Grafana dashboard metadata reader, with team and folder allowlists, and a curated five-document knowledge retriever with team-filtered, cited excerpts. These are library candidates, not WebUI tool integrations.
- A bounded read-only evidence broker that binds those two readers to one server-supplied principal, plus evidence-grounded Network, Communications, Platform, and default assistant prompt drafts with capability-gated conversation starters. They are not yet imported into Open WebUI or connected to a model.
- A fixed, 15-minute aggregate Loki SolarWinds log-count reader for Network and Platform teams. It can be enabled in the development broker but has no configured production HTTPS endpoint or token.
- A machine-readable ten-case evaluation catalogue that marks dated production examples and synthetic security fixtures separately from cases awaiting source evidence.
- An independent deterministic HA evidence classifier and bounded read-only Zabbix item adapter in the network platform. They do not activate triggers or notifications.

## Offline checks

```sh
PYTHONPATH=. python3.13 -m pytest -q intelligence/tests 'network observability/tests/test_ha_assurance.py' 'network observability/tests/test_ha_zabbix.py'
docker compose --profile candidate -f intelligence/deploy/compose.yaml config --quiet
# The disabled MCP overlay needs dummy required variables for offline config validation.
NAWARI_ZABBIX_API_URL=https://zabbix.example.invalid/api_jsonrpc.php \
NAWARI_MCP_ALLOWED_IP=127.0.0.1 \
NAWARI_MCP_TLS_DIR=/tmp \
docker compose --profile candidate --profile mcp-candidate \
  -f intelligence/deploy/compose.yaml -f intelligence/deploy/compose.mcp.yaml config --quiet
```

The Compose profiles are deliberately opt-in. A successful config check is not permission to run them on production. Review [readiness](docs/readiness.md), [model candidates](docs/model-candidates.md), [evaluation](docs/evaluation.md), and complete the release gate before starting any container.

## HA evidence contract

`classify_ha_group(evidence, now=..., verified_member_ids=..., freshness_policy=...)` accepts a group ID, exactly two observed physical members for the active/standby case, each with `id`, `reachable`, `role`, `observed_at`, and `source`, plus `synchronized`, `service_available`, an aggregate `observed_at` and `source`. A separate inventory verifier must supply the approved physical member IDs; device-supplied flags cannot assert identity. The freshness policy is keyed by trusted source ID and is not read from the evidence payload. An optional `virtual_ip` names a service endpoint and is never counted as a member. A sourced `previous_active` observation produces a separate `failover_event`; current `status` and `service_status`/`redundancy_status` report present health. Old or invalid failover history cannot make fresh current health unknown. Missing or stale current sources yield `unknown`; no member evidence yields `uninstrumented`.

The contract covers active/standby pairs only. Member role observations must fall within a 30-second poll window by default. Other metrics use trusted expected collection intervals up to one hour to determine freshness. `verified_physical_member_ids` checks canonical inventory bindings and distinct hardware serials. Without these records, health remains unknown. Switch stacks, active/active firewalls, WAN paths, and wireless SSO need separate vendor-specific adapters and role rules. Do not map simple ICMP reachability to HA readiness.
