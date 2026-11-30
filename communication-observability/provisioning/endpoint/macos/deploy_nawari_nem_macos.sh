#!/usr/bin/env bash
# MDM-managed extension for the official macOS STANDARD Zabbix agent.
# Deploy the official signed arm64/x86_64 agent PKG and approved Python runtime
# through MDM first. This script never installs Agent 2 or downloads a runtime.
set -euo pipefail
[[ "$(uname -s)" == Darwin ]] || { echo 'macOS is required' >&2; exit 1; }
[[ "$(id -u)" == 0 ]] || { echo 'Run through the approved root MDM deployment' >&2; exit 1; }
AGENT="${NAWARI_AGENT_BINARY:-/usr/local/sbin/zabbix_agentd}"
CONFIG="${NAWARI_AGENT_CONFIG:-/usr/local/etc/zabbix/zabbix_agentd.conf}"
PYTHON="${NAWARI_PYTHON_RUNTIME:?MDM must provide the approved Python runtime path}"
DEVICE_POLICY="${NAWARI_DEVICE_POLICY:?MDM must provide a per-device Zabbix TLS policy file}"
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
[[ -x "$AGENT" && -x "$PYTHON" && -f "$CONFIG" && -f "$DEVICE_POLICY" ]] || { echo 'Missing managed prerequisite' >&2; exit 1; }
AGENT_VERSION="$("$AGENT" -V)"
[[ "$AGENT_VERSION" == zabbix_agentd* ]] || { echo 'Standard macOS Zabbix agent is required' >&2; exit 1; }
# Integrating an existing corporate agent is an explicit MDM policy decision.
[[ "${NAWARI_INTEGRATE_EXISTING:-0}" == 1 ]] || { echo 'MDM must authorize integration with this existing agent configuration' >&2; exit 1; }
/usr/bin/grep -Eq '^TLSConnect=(psk|cert)$' "$DEVICE_POLICY" || { echo 'Per-device authenticated TLS policy is mandatory' >&2; exit 1; }
RESOURCE_HASH="$(cat "$SCRIPT_DIR/nawari_resources.py" "$SCRIPT_DIR/nawari_nem_probe.sh" | /usr/bin/shasum -a 256 | /usr/bin/awk '{print $1}')"
DEST="/usr/local/libexec/nawari-endpoint/1.1.0-${RESOURCE_HASH:0:16}"
mkdir -p "$DEST"
install -m 755 "$SCRIPT_DIR/nawari_nem_probe.sh" "$DEST/nawari_nem_probe.sh"
install -m 644 "$SCRIPT_DIR/nawari_resources.py" "$DEST/nawari_resources.py"
EXT="$(dirname "$CONFIG")/nawari-endpoint.conf"
BACKUP="$CONFIG.before-nawari-endpoint"
[[ -e "$BACKUP" ]] || cp -p "$CONFIG" "$BACKUP"
ATTEMPT_CONFIG="$(mktemp "${CONFIG}.attempt.XXXXXX")"
cp -p "$CONFIG" "$ATTEMPT_CONFIG"
ATTEMPT_EXT=""
if [[ -f "$EXT" ]]; then ATTEMPT_EXT="$(mktemp "${EXT}.attempt.XXXXXX")"; cp -p "$EXT" "$ATTEMPT_EXT"; fi
cleanup_attempt() {
  status=$?
  if [[ "$status" != 0 ]]; then
    cp -p "$ATTEMPT_CONFIG" "$CONFIG"
    if [[ -n "$ATTEMPT_EXT" ]]; then cp -p "$ATTEMPT_EXT" "$EXT"; else rm -f "$EXT"; fi
  fi
  rm -f "$ATTEMPT_CONFIG"
  [[ -z "$ATTEMPT_EXT" ]] || rm -f "$ATTEMPT_EXT"
}
trap cleanup_attempt EXIT
cat > "$EXT" <<EOF
# Standard macOS agent. Agent 2 SQLite buffering directives do not apply here.
Include=$DEVICE_POLICY
UserParameter=nawari.nem.all,/usr/bin/env NAWARI_PYTHON_RUNTIME="$PYTHON" PATH="/usr/bin:/bin:/usr/sbin:/sbin" /bin/bash "$DEST/nawari_nem_probe.sh" context
UserParameter=nawari.endpoint.identity,/usr/bin/env NAWARI_PYTHON_RUNTIME="$PYTHON" PATH="/usr/bin:/bin:/usr/sbin:/sbin" /bin/bash "$DEST/nawari_nem_probe.sh" identity
UserParameter=nawari.nem.gateway,/usr/bin/env NAWARI_PYTHON_RUNTIME="$PYTHON" PATH="/usr/bin:/bin:/usr/sbin:/sbin" /bin/bash "$DEST/nawari_nem_probe.sh" gateway
UserParameter=nawari.nem.dns,/usr/bin/env NAWARI_PYTHON_RUNTIME="$PYTHON" PATH="/usr/bin:/bin:/usr/sbin:/sbin" /bin/bash "$DEST/nawari_nem_probe.sh" dns
UserParameter=nawari.nem.service,/usr/bin/env NAWARI_PYTHON_RUNTIME="$PYTHON" PATH="/usr/bin:/bin:/usr/sbin:/sbin" /bin/bash "$DEST/nawari_nem_probe.sh" service
UserParameter=nawari.macos.resources,"$PYTHON" "$DEST/nawari_resources.py"
UserParameter=nawari.macos.interfaces.context,"$PYTHON" "$DEST/nawari_resources.py" interfaces
EOF
chmod 644 "$EXT"
/usr/bin/grep -Fxq "Include=$EXT" "$CONFIG" || printf '\nInclude=%s\n' "$EXT" >> "$CONFIG"
if ! "$AGENT" -c "$CONFIG" -T; then
  echo 'Agent validation failed; this deployment attempt will be rolled back' >&2
  exit 1
fi
# The deployment policy owns restart timing and service identity. Do not kill an
# unrelated agent or create a second root service. MDM runs the approved launchd
# restart after central host TLS configuration and rollback policy are ready.
echo 'Extension installed and configuration validated; MDM must perform its approved service restart and verify actual source item clocks.'
