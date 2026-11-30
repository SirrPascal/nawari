# Nawari local observability lab

This Compose project is an isolated Apple Silicon development environment. It
adds a Netdata Parent, Grafana Mimir, Grafana Loki, Grafana Alloy, and Blackbox
Exporter without recreating the existing Nawari Zabbix, Grafana, or PostgreSQL
containers.

It is a development lab, not a production topology. Mimir and Loki use local
filesystem storage, authentication is disabled on loopback-only HTTP ports,
and the generated local CA is not an enterprise trust anchor.

## Start

Generate local-only TLS and streaming material if `runtime/` is absent:

```sh
python3 ../prepare_server.py \
  --output-dir ./runtime \
  --address 127.0.0.1 \
  --api-key-file ./runtime/api-key
```

Then start the lab:

```sh
docker compose up -d
./validate.sh
./configure-grafana.sh
```

The generated runtime files and test log are ignored by Git. Do not commit
private keys or API keys.

## Loopback endpoints

| Component | Endpoint |
| --- | --- |
| Netdata Parent streaming | `127.0.0.1:19997` |
| Netdata Parent dashboard | `https://127.0.0.1:19998` |
| Mimir | `http://127.0.0.1:19009` |
| Loki | `http://127.0.0.1:13100` |
| Alloy | `http://127.0.0.1:12345` |
| Blackbox Exporter | `http://127.0.0.1:19115` |

Alloy scrapes the native macOS Netdata agent at `127.0.0.1:19999`, remote
writes selected metrics to Mimir, probes the Netdata API through Blackbox
Exporter, and forwards JSON lines from `spool/*.log` to Loki. Mimir metrics and
Loki logs have a seven-day local retention policy.

The native Mac child is deliberately not reconfigured by this lab. Connecting
it to this Parent requires a separately reviewed multi-destination streaming
change so the working server Parent configuration is preserved.

## Stop

```sh
docker compose down
```

Do not add `-v` unless the explicit goal is to delete all local lab history.

## macOS Netdata with a native Alloy collector

The lab normally uses Docker Desktop's `host.docker.internal` route to scrape
the native Mac agent. The UI publication and that scrape both depend on Docker
Desktop's host networking. See the [Docker Desktop networking guide](https://docs.docker.com/desktop/features/networking/networking-how-tos/).

If the route is unavailable, run the desktop Alloy binary as the logged-in
user with [macos-netdata.alloy](macos-netdata.alloy). It scrapes Netdata on
`127.0.0.1:19999` and writes to the lab Mimir listener on
`127.0.0.1:19009`. The configuration labels these observations
`collector=alloy-native` and `source=netdata-child`. Run one collector for the
native agent if both routes become healthy, to avoid duplicate collection.

For the fallback, keep the Alloy UI on Mac loopback. Use this invocation in
a user LaunchAgent or in a terminal.

```sh
alloy run --server.http.listen-addr=127.0.0.1:12345 \
  --storage.path="$HOME/Library/Application Support/Nawari Desktop/native-alloy-state" \
  macos-netdata.alloy
```

Check `http://127.0.0.1:12345/-/ready`. Query
`up{collector="alloy-native"}` through Grafana's Mimir datasource and check
that it returns a current value of 1. The container Alloy collector stays on
the lab network and continues forwarding logs and traces. Its container UI
depends on Docker Desktop's port publication. This fallback leaves the Linux
production configuration independent.

When desktop Grafana cannot reach the lab through the Docker host alias,
attach the **local** Grafana container to the lab bridge. Docker keeps the
attachment for that container across restarts. Reapply it after recreating
the container if the new container is missing the lab bridge.

```sh
docker network connect nawari-local-observability_default nawari-grafana
```

In local Grafana, set the lab Mimir and Loki datasource URLs to
`http://mimir:9009/prometheus` and `http://loki:3100`. Use
`http://tempo:3200` and the `X-Scope-OrgID: default` header for the desktop
Tempo datasource. The desktop verification uses `nawari-desktop-tempo`
because the existing `nawari-tempo` datasource is managed by provisioning.
