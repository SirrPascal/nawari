#!/bin/sh
set -eu

expected_netdata="${NAWARI_NETDATA_VERSION:-2.12.3}"
script_dir="$(CDPATH= cd -- "$(dirname "$0")" && pwd)"
target_volume="${1:-/}"
payload_dir="${target_volume%/}/usr/local/libexec/nawari"
[ -f "$payload_dir/nawari.plugin" ] || payload_dir="/usr/local/libexec/nawari"
[ -f "$payload_dir/nawari.plugin" ] || payload_dir="$script_dir"

find_netdata() {
  for candidate in \
    "${NETDATA_BIN:-}" \
    /opt/netdata/sbin/netdata \
    /usr/local/sbin/netdata \
    /opt/homebrew/sbin/netdata \
    /usr/local/opt/netdata/sbin/netdata; do
    if [ -n "$candidate" ] && [ -x "$candidate" ]; then
      printf '%s\n' "$candidate"
      return 0
    fi
  done
  return 1
}

netdata_bin="$(find_netdata || true)"
if [ -z "$netdata_bin" ]; then
  printf 'A compatible Netdata installation was not found. Install Netdata %s using the approved operator method, then retry.\n' "$expected_netdata" >&2
  exit 1
fi
machine_arch="$(uname -m)"
plugin_arch="$(file "$payload_dir/nawari.plugin" 2>/dev/null || true)"
if [ "$machine_arch" = "arm64" ]; then
  printf '%s' "$plugin_arch" | grep -Eiq 'arm64' || { printf 'Collector architecture does not match this Mac: %s\n' "$plugin_arch" >&2; exit 1; }
elif [ "$machine_arch" = "x86_64" ]; then
  printf '%s' "$plugin_arch" | grep -Eiq 'x86_64|x86-64' || { printf 'Collector architecture does not match this Mac: %s\n' "$plugin_arch" >&2; exit 1; }
else
  printf 'Unsupported Mac architecture: %s\n' "$machine_arch" >&2
  exit 1
fi
installed="$("$netdata_bin" -v 2>/dev/null | awk '{print $2}' | sed 's/^v//')"
if [ "$installed" != "$expected_netdata" ]; then
  printf 'Netdata %s is required; found %s. Installation stopped without changes.\n' "$expected_netdata" "${installed:-none}" >&2
  exit 1
fi

netdata_path() {
  key="$1"
  value="$("$netdata_bin" -W "$key" 2>/dev/null || true)"
  [ -n "$value" ] && printf '%s\n' "$value"
}

plugin_dir="$(netdata_path pluginsdir || true)"
config_dir="${NAWARI_NETDATA_CONFIG_DIR:-$(netdata_path userconfigdir || true)}"
vardir="$(netdata_path vardir || true)"
brew_bin=""
for candidate in /opt/homebrew/bin/brew /usr/local/bin/brew; do
  if [ -x "$candidate" ]; then
    brew_bin="$candidate"
    break
  fi
done
brew_prefix=""
if [ -n "$brew_bin" ]; then
  brew_prefix="$("$brew_bin" --prefix netdata 2>/dev/null || true)"
  brew_root="$("$brew_bin" --prefix 2>/dev/null || true)"
  if [ -n "$brew_prefix" ] && [ -z "${NAWARI_NETDATA_CONFIG_DIR:-}" ] && [ -n "$brew_root" ] && [ -f "$brew_root/etc/netdata/netdata.conf" ]; then
    case "$netdata_bin" in "$brew_root"/*) config_dir="$brew_root/etc/netdata" ;; esac
  fi
fi
if [ -z "$plugin_dir" ] || [ -z "$config_dir" ]; then
  for prefix in "$brew_prefix" /opt/homebrew/opt/netdata /usr/local/opt/netdata /opt/netdata; do
    if [ -n "$prefix" ] && [ -d "$prefix" ]; then
      plugin_dir="${plugin_dir:-$prefix/libexec/netdata/plugins.d}"
      config_dir="${config_dir:-$prefix/etc/netdata}"
      vardir="${vardir:-$prefix/var}"
      break
    fi
  done
fi
if [ -z "$plugin_dir" ] || [ -z "$config_dir" ]; then
  prefix="$(CDPATH= cd -- "$(dirname "$netdata_bin")/.." && pwd)"
  plugin_dir="${plugin_dir:-$prefix/libexec/netdata/plugins.d}"
  config_dir="${config_dir:-$prefix/etc/netdata}"
fi
backup_dir="${NAWARI_BACKUP_DIR:-$config_dir/nawari-rollback}"
state_dir="${NAWARI_STATE_DIR:-${vardir:-$(dirname "$config_dir")/var/lib/netdata}/nawari}"
timestamp="$(date -u +%Y%m%dT%H%M%SZ)"
install -d -m 0700 "$backup_dir"
install -d -m 0700 "$state_dir" "$state_dir/queue"
for target in "$plugin_dir/nawari.plugin" "$config_dir/nawari-collector.json"; do
  if [ -f "$target" ]; then
    cp -p "$target" "$backup_dir/$(basename "$target").$timestamp"
  fi
done
install -d -m 0755 "$plugin_dir"
staged_plugin="$(mktemp "$plugin_dir/.nawari.plugin.XXXXXX")"
trap 'rm -f "$staged_plugin"' EXIT HUP INT TERM
install -m 0755 "$payload_dir/nawari.plugin" "$staged_plugin"
mv -f "$staged_plugin" "$plugin_dir/nawari.plugin"
if [ -n "${NAWARI_COLLECTOR_POLICY:-}" ]; then
  staged_policy="$(mktemp "$config_dir/.nawari-policy.XXXXXX")"
  install -m 0600 "$NAWARI_COLLECTOR_POLICY" "$staged_policy"
  mv -f "$staged_policy" "$config_dir/nawari-collector.json"
  printf 'Installed the supplied endpoint policy.
'
elif [ ! -f "$config_dir/nawari-collector.json" ]; then
 install -d -m 0755 "$config_dir"
 sed "s|__PREFIX__|$(dirname "$config_dir")|g" "$payload_dir/nawari-collector.example.json" > "$config_dir/nawari-collector.json.pending"
  chmod 0600 "$config_dir/nawari-collector.json.pending"
  mv "$config_dir/nawari-collector.json.pending" "$config_dir/nawari-collector.json"
  printf 'Edit %s with approved targets and credentials before restarting Netdata.\n' "$config_dir/nawari-collector.json"
else
  printf 'Preserved existing %s.\n' "$config_dir/nawari-collector.json"
fi

# Dynamic per-endpoint enrollment:
# If /etc/nawari/enrollment.json or NAWARI_ENROLLMENT_TOKEN is available,
# dynamically contact Nawari server to enroll this endpoint,
# obtain dedicated streaming bearer credentials, write locked-down stream.conf (0600),
# and securely delete the one-time enrollment token file.
enrollment_bootstrap="/etc/nawari/enrollment.json"
enrollment_token="${NAWARI_ENROLLMENT_TOKEN:-}"
nawari_server_url="${NAWARI_SERVER_URL:-}"

if [ -f "$enrollment_bootstrap" ]; then
  if command -v python3 >/dev/null 2>&1; then
    enrollment_token="$(python3 -c "import json; d=json.load(open('$enrollment_bootstrap')); print(d.get('enrollment_token',''))" 2>/dev/null || true)"
    nawari_server_url="$(python3 -c "import json; d=json.load(open('$enrollment_bootstrap')); print(d.get('server_url',''))" 2>/dev/null || true)"
  fi
fi

if [ -n "$enrollment_token" ] && [ -n "$nawari_server_url" ]; then
  printf 'Performing dynamic per-endpoint enrollment against %s...\n' "$nawari_server_url"
  hw_uuid="$(ioreg -rd1 -c IOPlatformExpertDevice 2>/dev/null | awk -F'"' '/IOPlatformUUID/{print $4}' || true)"
  hw_serial="$(ioreg -rd1 -c IOPlatformExpertDevice 2>/dev/null | awk -F'"' '/IOPlatformSerialNumber/{print $4}' || true)"
  hw_mac="$(ifconfig en0 2>/dev/null | awk '/ether/{print $2}' || true)"
  hn="$(hostname || true)"
  os_ver="$(sw_vers -productVersion 2>/dev/null || true)"

  enroll_json="$(printf '{"hostname":"%s","os_family":"darwin","os_version":"%s","hardware":{"chassis_uuid":"%s","serial_number":"%s","mac_address":"%s"}}' \
    "$hn" "$os_ver" "$hw_uuid" "$hw_serial" "$hw_mac")"

  enroll_resp="$(curl -sS -m 10 -X POST "$nawari_server_url/api/v1/endpoints/enroll" \
    -H "Authorization: Bearer $enrollment_token" \
    -H "Content-Type: application/json" \
    -d "$enroll_json" 2>/dev/null || true)"

  if [ -n "$enroll_resp" ] && printf '%s' "$enroll_resp" | grep -q '"status"[[:space:]]*:[[:space:]]*"enrolled"'; then
    printf 'Dynamic enrollment successful.\n'
    if command -v python3 >/dev/null 2>&1; then
      stream_content="$(printf '%s' "$enroll_resp" | python3 -c "import sys, json; print(json.load(sys.stdin).get('stream_conf',''))" 2>/dev/null || true)"
      if [ -n "$stream_content" ]; then
        printf '%s\n' "$stream_content" > "$config_dir/stream.conf.pending"
        chmod 0600 "$config_dir/stream.conf.pending"
        chown root:wheel "$config_dir/stream.conf.pending" 2>/dev/null || true
        mv "$config_dir/stream.conf.pending" "$config_dir/stream.conf"
        printf 'Installed secured stream.conf with per-device streaming bearer credentials (0600).\n'
      fi
    fi
    rm -f "$enrollment_bootstrap"
  else
    printf 'Dynamic enrollment failed or deferred.\n' >&2
  fi
fi

if command -v brew >/dev/null 2>&1 && brew services list 2>/dev/null | awk '$1 == "netdata" {found=1} END {exit !found}'; then
  brew services restart netdata
elif command -v launchctl >/dev/null 2>&1; then
  label="$(launchctl list 2>/dev/null | awk '$3 ~ /netdata/ {print $3; exit}')"
  if [ -n "$label" ]; then
    launchctl kickstart -k "system/$label" 2>/dev/null || launchctl kickstart -k "gui/$(id -u)/$label"
  else
    printf 'Netdata is installed but its launch service was not detected; restart it before verification.\n' >&2
  fi
else
  printf 'Netdata is installed but its service manager was not detected; restart it before verification.\n' >&2
fi
printf 'Netdata was treated as the pinned managed prerequisite; it was not replaced or reinstalled.\n'

