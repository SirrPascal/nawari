#!/bin/bash
# Narrow root adapter for an existing, root-managed Compose application only.
set -euo pipefail
export PATH=/usr/bin:/bin
[[ $(hostname -s) == mon-grafana01 ]]
if [[ ${1:-} == health && $# == 1 ]]; then
  for name in nawari-zabbix-server nawari-zabbix-web nawari-grafana nawari-postgres nawari-loki nawari-network-core-api-1 nawari-network-core-proxy-1 nawari-network-core-postgres-1; do
    [[ $(docker inspect --format '{{.State.Health.Status}}' "$name") == healthy ]] || { echo "$name unhealthy" >&2; exit 1; }
  done
  [[ $(docker inspect --format '{{.State.Running}}' nawari-network-core-worker-1) == true ]]
  echo '{"services":"healthy"}'
  exit 0
fi
cd /etc/nawari-deploy/core
[[ $(stat -c '%u:%a' .) == 0:700 ]]
repo=$(cat repository)
[[ $repo =~ ^ghcr.io/[a-z0-9_-]+/[a-z0-9_-]+/nawari-core$ ]]
project=$(cat project)
[[ $project =~ ^[a-z0-9_-]+$ ]]
if docker inspect nawari-core >/dev/null 2>&1; then
  [[ $(docker inspect --format '{{index .Config.Labels "com.docker.compose.project"}}' nawari-core) == "$project" ]]
fi
case "$1" in
  status)
    [[ $# == 1 ]]
    image=$(docker inspect --format '{{.Config.Image}}' nawari-core)
    [[ $image == "$repo"@sha256:* ]]
    revision=$(docker inspect --format '{{index .Config.Labels "org.opencontainers.image.revision"}}' nawari-core)
    [[ $revision =~ ^[a-f0-9]{40}$ ]]
    health=$(docker inspect --format '{{.State.Health.Status}}' nawari-core)
    printf '{"revision":"%s","digest":"%s","health":"%s"}\n' "$revision" "${image#*@}" "$health"
    ;;
  set)
    [[ $# == 2 && $2 =~ ^sha256:[a-f0-9]{64}$ ]]
    export NAWARI_DEPLOY_IMAGE="$repo@$2"
    docker image inspect "$NAWARI_DEPLOY_IMAGE" >/dev/null 2>&1 || docker pull "$NAWARI_DEPLOY_IMAGE" >&2
    docker compose --project-name "$project" -f compose.yaml up -d --no-build --no-deps --pull never nawari-core >&2
    echo '{}'
    ;;
  *) exit 2 ;;
esac
