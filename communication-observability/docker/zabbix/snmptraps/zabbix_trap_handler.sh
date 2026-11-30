#!/bin/bash
# ==============================================================================
# NAWARI — Production SNMP Trap Handler & Canonical Device Attribution
# Target: zabbix-snmptraps (Net-SNMP 5.9.4 / Alpine 7.4.0)
# Reference: communication-observability/docs/monitoring/avaya_sbce_trap_integration_matrix.md
# ==============================================================================
set -e

ZABBIX_TRAPS_FILE="${ZABBIX_USER_HOME_DIR:-/var/lib/zabbix}/snmptraps/snmptraps.log"
ZBX_SNMP_TRAP_DATE_FORMAT=${ZBX_SNMP_TRAP_DATE_FORMAT:-"+%Y-%m-%dT%T%z"}
ZBX_SNMP_TRAP_FORMAT=${ZBX_SNMP_TRAP_FORMAT:-$'\n'}
ZBX_SNMP_TRAP_USE_DNS=${ZBX_SNMP_TRAP_USE_DNS:-"false"}
date=$(date "$ZBX_SNMP_TRAP_DATE_FORMAT")

# Line 1: Hostname from snmptrapd
read -r host || host="<UNKNOWN>"
# Line 2: Transport endpoint, e.g. "UDP: [10.2.156.132]:51234->[10.2.1.58]:162"
read -r sender || sender="UDP: [0.0.0.0]:0->[0.0.0.0]:162"

vars=""
trap_address=""
affected_ip=""
ambiguous_affected_ip=false

record_affected_ip() {
    candidate_ip="$1"
    if [ -z "$affected_ip" ]; then
        affected_ip="$candidate_ip"
    elif [ "$affected_ip" != "$candidate_ip" ]; then
        ambiguous_affected_ip=true
    fi
}

# Parse varbind list from stdin
while read -r oid val; do
    [ -z "$oid" ] && continue

    if [ -z "$vars" ]; then
        vars="$oid = $val"
    else
        vars="$vars$ZBX_SNMP_TRAP_FORMAT$oid = $val"
    fi

    # Check for RFC 2576 / RFC 3584 snmpTrapAddress.0 (proxy trap address)
    if [[ "$oid" =~ snmpTrapAddress\.0 ]] || [[ "$oid" =~ 1\.3\.6\.1\.6\.3\.18\.1\.3\.0 ]]; then
        trap_address="$val"
    fi

    # Canonical Device Attribution from varbind payload:
    # 1. Check for SIPAVSBCE2 indicators:
    #    - IP 10.2.156.132
    #    - Hostname SIPAVSBCE2, ASBCE, or avaya-sbce-02
    #    - Authoritative EngineID 80001f88802848ab388877dc6300000000
    if [[ "$val" =~ 10\.2\.156\.132 ]] || [[ "$val" =~ (SIPAVSBCE2|ASBCE|avaya-sbce-02) ]] || [[ "$val" =~ 80001f88802848ab388877dc6300000000 ]]; then
        record_affected_ip "10.2.156.132"
    # 2. Check for Hdq-AVSBC indicators:
    #    - IP 10.2.156.131
    #    - Hostname Hdq-AVSBC or avaya-sbce-01
    elif [[ "$val" =~ 10\.2\.156\.131 ]] || [[ "$val" =~ (Hdq-AVSBC|avaya-sbce-01) ]]; then
        record_affected_ip "10.2.156.131"
    # 3. Check for Avaya System Manager (SMGR) indicators:
    #    - IP 10.2.156.21
    #    - Hostname System-Manager, SMGR, or Avaya-Aura-System-Manager
    #    - Authoritative EngineID 80001f8880b092b8778aa9815e00000000
    elif [[ "$val" =~ 10\.2\.156\.21 ]] || [[ "$val" =~ (System-Manager|SMGR|Avaya-Aura-System-Manager|Hdq-AVSMGR) ]] || [[ "$val" =~ 80001f8880b092b8778aa9815e00000000 ]]; then
        record_affected_ip "10.2.156.21"
    # 4. Check for Avaya Session Manager 1 (Hdq-AVSM1) indicators:
    #    - IP 10.2.156.22
    #    - Hostname Hdq-AVSM1 or HQ-ASM01
    #    - Authoritative EngineID 80001f8880a017d248bba0815e00000000
    elif [[ "$val" =~ 10\.2\.156\.22 ]] || [[ "$val" =~ (Hdq-AVSM1|HQ-ASM01) ]] || [[ "$val" =~ 80001f8880a017d248bba0815e00000000 ]]; then
        record_affected_ip "10.2.156.22"
    # 5. Check for Avaya Session Manager 2 (DR-AVSM2) indicators:
    #    - IP 10.2.156.24
    #    - Hostname DR-AVSM2 or DR-ASM02
    #    - Authoritative EngineID 80001f88805e01d0594390ba5e00000000
    elif [[ "$val" =~ 10\.2\.156\.24 ]] || [[ "$val" =~ (DR-AVSM2|DR-ASM02) ]] || [[ "$val" =~ 80001f88805e01d0594390ba5e00000000 ]]; then
        record_affected_ip "10.2.156.24"
    # 6. Check for Avaya Aura Device Services (Hdq-AVAADS) indicators:
    #    - IP 10.2.156.33
    #    - Hostname Hdq-AVAADS or AVAADS
    #    - Authoritative EngineID 80001f8880b193de7f5bf3b65e00000000
    elif [[ "$val" =~ 10\.2\.156\.33 ]] || [[ "$val" =~ (Hdq-AVAADS|AVAADS) ]] || [[ "$val" =~ 80001f8880b193de7f5bf3b65e00000000 ]]; then
        record_affected_ip "10.2.156.33"
    # 7. Check for Avaya Aura Web Gateway (Hdq-AVAWG) indicators:
    #    - IP 10.2.156.48
    #    - Hostname Hdq-AVAWG or AVAWG
    #    - Authoritative EngineID 80001f8880150e8259cc1cf35e00000000
    elif [[ "$val" =~ 10\.2\.156\.48 ]] || [[ "$val" =~ (Hdq-AVAWG|AVAWG) ]] || [[ "$val" =~ 80001f8880150e8259cc1cf35e00000000 ]]; then
        record_affected_ip "10.2.156.48"
    # 8. Check for Avaya Breeze (Hdq-AVBRZ) indicators:
    #    - IP 10.2.156.51
    #    - Hostname Hdq-AVBRZ or AVBRZ
    elif [[ "$val" =~ 10\.2\.156\.51 ]] || [[ "$val" =~ (Hdq-AVBRZ|AVBRZ) ]]; then
        record_affected_ip "10.2.156.51"
    fi
done

# Extract transport sender IP from transport address
sender_addr="127.0.0.1"
if [[ ${sender} =~ \[([^]]+)\] ]]; then
    sender_addr="${BASH_REMATCH[1]}"
fi

# Payload attribution is accepted from the device itself or a configured trap
# proxy. This prevents an arbitrary sender from claiming another device by
# placing its address or name in a varbind.
trusted_proxies=" ${NAWARI_TRUSTED_TRAP_PROXIES:-10.2.156.45} "
trusted_proxies="${trusted_proxies//,/ }"
is_trusted_proxy=false
case "$trusted_proxies" in
    *" $sender_addr "*) is_trusted_proxy=true ;;
esac

# Canonical Sender Attribution Hierarchy:
# Tier 1: direct sender identity or trusted-proxy payload/EngineID attribution
# Tier 2: trusted-proxy RFC 2576 forwarded trap address
# Tier 3: physical transport IP that dispatched the UDP packet
if [ "$ambiguous_affected_ip" = false ] && [ -n "$affected_ip" ] && \
    { [ "$sender_addr" = "$affected_ip" ] || [ "$is_trusted_proxy" = true ]; }; then
    canonical_sender="$affected_ip"
elif [ -n "$trap_address" ] && [ "$is_trusted_proxy" = true ]; then
    canonical_sender="$trap_address"
else
    canonical_sender="$sender_addr"
fi

# Prevent Zabbix trap header injection attacks
date_regex=$(echo "$ZBX_SNMP_TRAP_DATE_FORMAT" | sed -e 's/^+//g' \
        -e 's/%Y/[0-9]\{4\}/g' \
        -e 's/%m/[0-9]\{2\}/g' \
        -e 's/%d/[0-9]\{2\}/g' \
        -e 's/%T/[0-9]\{2\}:[0-9]\{2\}:[0-9]\{2\}/g' \
        -e 's/%z/[\+\-][0-9]\{4\}/g' \
        -e 's/%H/[0-9]\{2\}/g' \
        -e 's/%M/[0-9]\{2\}/g' \
        -e 's/%S/[0-9]\{2\}/g')

zbx_trap_regex="$date_regex ZBXTRAP"
if echo "$vars" | grep -qE "$zbx_trap_regex"; then
    exit 0
fi

mkdir -p "$(dirname "$ZABBIX_TRAPS_FILE")"
printf '%s ZBXTRAP %s%s%s%s%s\n' \
    "$date" "$canonical_sender" "$ZBX_SNMP_TRAP_FORMAT" "$sender" \
    "$ZBX_SNMP_TRAP_FORMAT" "$vars" >> "$ZABBIX_TRAPS_FILE"
