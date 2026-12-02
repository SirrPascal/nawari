#!/usr/bin/env bash
# Install only the restricted source staging controller on mon-grafana01.
set -euo pipefail

if [[ "${EUID}" -ne 0 ]]; then
    echo "Run as root after auditing the server checkout." >&2
    exit 1
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"
RUNNER_USER="nawari-runner"
RUNNER_HOME="/home/${RUNNER_USER}/actions-runner"
SUDOERS_TARGET="/etc/sudoers.d/nawari-stage-release"

id "${RUNNER_USER}" >/dev/null
if id -nG "${RUNNER_USER}" | grep -qw docker; then
    echo "Runner account must not belong to the docker group." >&2
    exit 1
fi
test -d "${RUNNER_HOME}/_work/_temp"
command -v visudo >/dev/null

install -o root -g root -m 0750 \
    "${PROJECT_ROOT}/scripts/deploy/stage_release.py" \
    /usr/local/bin/nawari-stage-release
install -o root -g root -m 0440 \
    "${PROJECT_ROOT}/deploy/security/sudoers_nawari_stage_release" \
    "${SUDOERS_TARGET}"
visudo -cf "${SUDOERS_TARGET}"
echo "Restricted release staging controller installed."
