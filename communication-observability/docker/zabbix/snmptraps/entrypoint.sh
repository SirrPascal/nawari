#!/bin/sh
# Render runtime-only SNMPv3 USM configuration, then start snmptrapd.
set -eu

BASE_CONF="${SNMPTRAPD_BASE_CONF:-/etc/snmp/snmptrapd.conf.base}"
umask 077
if [ -n "${SNMPTRAPD_TARGET_CONF:-}" ]; then
    TARGET_CONF="${SNMPTRAPD_TARGET_CONF}"
else
    RUNTIME_DIR=$(mktemp -d /tmp/nawari-snmptrapd.XXXXXX)
    TARGET_CONF="${RUNTIME_DIR}/snmptrapd.conf"
fi

fail() {
    printf 'nawari snmptrapd: %s\n' "$*" >&2
    exit 64
}

read_secret() {
    variable_name="$1"
    eval "secret_path=\${${variable_name}:-}"
    [ -n "${secret_path}" ] || fail "${variable_name} must name a readable secret file"
    [ -r "${secret_path}" ] || fail "${variable_name} must name a readable secret file: ${secret_path}"
    record_count=$(awk 'END { print NR }' "${secret_path}")
    [ "${record_count}" -eq 1 ] || fail "${variable_name} secret file must contain exactly one line"
    if LC_ALL=C grep -q "$(printf '\r')" "${secret_path}"; then
        fail "${variable_name} secret file must not contain carriage returns"
    fi
    secret_value=""
    IFS= read -r secret_value < "${secret_path}" || [ -n "${secret_value}" ]
    [ -n "${secret_value}" ] || fail "${variable_name} secret file is empty"
    printf '%s' "${secret_value}"
}

validate_protocol() {
    protocol="$1"
    kind="$2"
    case "${kind}:${protocol}" in
        auth:SHA|auth:SHA-224|auth:SHA-256|auth:SHA-384|auth:SHA-512) ;;
        priv:AES|priv:AES-128|priv:AES-192|priv:AES-256) ;;
        *) fail "unsupported ${kind} protocol: ${protocol}" ;;
    esac
}

validate_engine_id() {
    engine_id="$1"
    label="$2"
    engine_hex=${engine_id#0x}
    [ "${engine_hex}" != "${engine_id}" ] || \
        fail "${label} must be a hexadecimal engine ID beginning with 0x"
    [ -n "${engine_hex}" ] || fail "${label} must include hexadecimal digits"
    case "${engine_hex}" in
        *[!0-9A-Fa-f]*) fail "${label} contains non-hexadecimal characters" ;;
    esac
}

validate_security_name() {
    security_name="$1"
    label="$2"
    [ -n "${security_name}" ] || fail "${label} must not be empty"
    case "${security_name}" in
        *[!A-Za-z0-9_.-]*) fail "${label} contains unsupported characters" ;;
    esac
}

validate_handler() {
    handler_path="$1"
    case "${handler_path}" in
        /*) ;;
        *) fail "SNMPTRAP_HANDLER must be an absolute path" ;;
    esac
    case "${handler_path}" in
        *[!A-Za-z0-9_./-]*) fail "SNMPTRAP_HANDLER contains unsupported characters" ;;
    esac
    [ -f "${handler_path}" ] && [ -x "${handler_path}" ] || \
        fail "SNMPTRAP_HANDLER must name an executable file: ${handler_path}"
}

escape_token() {
    printf '%s' "$1" | sed 's/\\/\\\\/g; s/"/\\"/g'
}

append_user() {
    engine_id="$1"
    security_name="$2"
    auth_protocol="$3"
    auth_pass="$4"
    priv_protocol="$5"
    priv_pass="$6"

    validate_engine_id "${engine_id}" "engine ID for ${security_name}"
    escaped_auth=$(escape_token "${auth_pass}")
    escaped_priv=$(escape_token "${priv_pass}")
    printf 'createUser -e %s %s %s "%s" %s "%s"\n' \
        "${engine_id}" "${security_name}" "${auth_protocol}" "${escaped_auth}" \
        "${priv_protocol}" "${escaped_priv}" >> "${TARGET_CONF}"
}

[ -r "${BASE_CONF}" ] || fail "base configuration is not readable: ${BASE_CONF}"

SBCE_AUTH_PASS=$(read_secret AVAYA_SBCE_SNMP_AUTH_PASS_FILE)
SBCE_PRIV_PASS=$(read_secret AVAYA_SBCE_SNMP_PRIV_PASS_FILE)
SMGR_AUTH_PASS=$(read_secret AVAYA_SMGR_SNMP_AUTH_PASS_FILE)
SMGR_PRIV_PASS=$(read_secret AVAYA_SMGR_SNMP_PRIV_PASS_FILE)

SBCE_USER="${AVAYA_SBCE_SNMP_SEC_NAME:-Observability}"
SBCE_AUTH_PROTOCOL="${AVAYA_SBCE_SNMP_AUTH_PROTO:-SHA}"
SBCE_PRIV_PROTOCOL="${AVAYA_SBCE_SNMP_PRIV_PROTO:-AES}"
SMGR_USER="${AVAYA_SMGR_SNMP_SEC_NAME:-Observability}"
SMGR_AUTH_PROTOCOL="${AVAYA_SMGR_SNMP_AUTH_PROTO:-SHA}"
SMGR_PRIV_PROTOCOL="${AVAYA_SMGR_SNMP_PRIV_PROTO:-AES}"
TRAP_HANDLER="${SNMPTRAP_HANDLER:-/usr/sbin/zabbix_trap_handler.sh}"

validate_security_name "${SBCE_USER}" AVAYA_SBCE_SNMP_SEC_NAME
validate_security_name "${SMGR_USER}" AVAYA_SMGR_SNMP_SEC_NAME
validate_protocol "${SBCE_AUTH_PROTOCOL}" auth
validate_protocol "${SBCE_PRIV_PROTOCOL}" priv
validate_protocol "${SMGR_AUTH_PROTOCOL}" auth
validate_protocol "${SMGR_PRIV_PROTOCOL}" priv
validate_handler "${TRAP_HANDLER}"

escaped_handler=$(printf '%s' "${TRAP_HANDLER}" | sed 's/[&|]/\\&/g')
sed "s|@TRAP_HANDLER@|${escaped_handler}|g" "${BASE_CONF}" > "${TARGET_CONF}"
[ "$(grep -c '^traphandle default /bin/bash /' "${TARGET_CONF}")" -eq 1 ] || \
    fail "rendered configuration must contain exactly one absolute trap handler"
chmod 600 "${TARGET_CONF}"

printf '\nauthUser log,execute,net -s usm %s priv\n' "${SBCE_USER}" >> "${TARGET_CONF}"
if [ "${SMGR_USER}" != "${SBCE_USER}" ]; then
    printf 'authUser log,execute,net -s usm %s priv\n' "${SMGR_USER}" >> "${TARGET_CONF}"
fi

append_user "${AVAYA_SBCE_ENGINE_ID_132:-0x80001f88802848ab388877dc6300000000}" \
    "${SBCE_USER}" "${SBCE_AUTH_PROTOCOL}" "${SBCE_AUTH_PASS}" \
    "${SBCE_PRIV_PROTOCOL}" "${SBCE_PRIV_PASS}"

if [ -n "${AVAYA_SBCE_ENGINE_ID_131:-}" ]; then
    append_user "${AVAYA_SBCE_ENGINE_ID_131}" "${SBCE_USER}" \
        "${SBCE_AUTH_PROTOCOL}" "${SBCE_AUTH_PASS}" \
        "${SBCE_PRIV_PROTOCOL}" "${SBCE_PRIV_PASS}"
fi

for engine_id in \
    "${AVAYA_SMGR_ENGINE_ID:-0x80001f8880b092b8778aa9815e00000000}" \
    "${AVAYA_SM1_ENGINE_ID:-0x80001f8880a017d248bba0815e00000000}" \
    "${AVAYA_SM2_ENGINE_ID:-0x80001f88805e01d0594390ba5e00000000}" \
    "${AVAYA_AADS_ENGINE_ID:-0x80001f8880b193de7f5bf3b65e00000000}" \
    "${AVAYA_AWG_ENGINE_ID:-0x80001f8880150e8259cc1cf35e00000000}"
do
    append_user "${engine_id}" "${SMGR_USER}" "${SMGR_AUTH_PROTOCOL}" \
        "${SMGR_AUTH_PASS}" "${SMGR_PRIV_PROTOCOL}" "${SMGR_PRIV_PASS}"
done

if [ -n "${AVAYA_BRZ_ENGINE_ID:-}" ]; then
    append_user "${AVAYA_BRZ_ENGINE_ID}" "${SMGR_USER}" \
        "${SMGR_AUTH_PROTOCOL}" "${SMGR_AUTH_PASS}" \
        "${SMGR_PRIV_PROTOCOL}" "${SMGR_PRIV_PASS}"
fi

case "${1:-}" in
    --validate-config)
        printf 'SNMPv3 receiver configuration validated; runtime file mode 0600.\n'
        exit 0
        ;;
    "") ;;
    *) fail "unsupported entrypoint argument: $1" ;;
esac

exec /usr/sbin/snmptrapd -n -t -X -C -c "${TARGET_CONF}" -Lo -A --doNotFork=yes
