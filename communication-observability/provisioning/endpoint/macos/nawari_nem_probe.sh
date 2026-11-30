#!/usr/bin/env bash
# provisioning/endpoint/macos/nawari_nem_probe.sh
# Nawari End-User Network Experience Monitoring (EU-NEM) - macOS Darwin Probe
# Lightweight, non-privileged diagnostic script for Zabbix Agent Active Checks.
# Discovers hardware identity, network adapters, Wi-Fi radio metrics, and passive application
# connections on macOS.

ACTION="${1:-all}"
CORP_DNS_HOST="${2:-corp.kenya-airways.com}"
CORP_SVC_HOST="${3:-10.2.1.10}"
CORP_SVC_PORT="${4:-389}"

"${NAWARI_PYTHON_RUNTIME:-python3}" - "$ACTION" "$CORP_DNS_HOST" "$CORP_SVC_HOST" "$CORP_SVC_PORT" <<'PYTHON'
import json
import os
import re
import socket
import subprocess
import sys
import time

action = sys.argv[1]
corp_dns_host = sys.argv[2]
corp_svc_host = sys.argv[3]
corp_svc_port = int(sys.argv[4])

def run_cmd(cmd):
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, check=True, timeout=3)
        return res.stdout.strip()
    except Exception:
        return ""

def get_endpoint_identity():
    computer_name = run_cmd(["scutil", "--get", "ComputerName"]) or os.uname().nodename
    model = run_cmd(["sysctl", "-n", "hw.model"]) or "Mac"
    os_ver = run_cmd(["sw_vers", "-productVersion"]) or "macOS"
    os_name = run_cmd(["sw_vers", "-productName"]) or "macOS"
    os_build = run_cmd(["sw_vers", "-buildVersion"]) or ""
    arch = os.uname().machine

    # Extract hardware UUID
    ioreg_out = run_cmd(["ioreg", "-rd1", "-c", "IOPlatformExpertDevice"])
    uuid = ""
    for line in ioreg_out.splitlines():
        if "IOPlatformUUID" in line:
            parts = line.split("=")
            if len(parts) > 1:
                uuid = parts[1].strip().strip('"')
                break

    serial = ""
    for line in ioreg_out.splitlines():
        if "IOPlatformSerialNumber" in line:
            parts = line.split("=")
            if len(parts) > 1:
                serial = parts[1].strip().strip('"')
                break

    return {
        "computer_name": computer_name,
        "domain": run_cmd(["scutil", "--get", "DomainName"]) or "",
        "os_name": os_name,
        "os_version": os_ver,
        "os_build": os_build,
        "os_arch": arch,
        "hardware_vendor": "Apple Inc.",
        "hardware_model": model,
        "serial_number": serial,
        "chassis_uuid": uuid,
        "identity_anchor": uuid or computer_name
    }

def get_network_interfaces():
    adapters = []
    vpn_active = False
    vpn_interfaces = []

    # Check default route
    route_out = run_cmd(["route", "-n", "get", "default"])
    gw = None
    iface = None
    for line in route_out.splitlines():
        line = line.strip()
        if line.startswith("gateway:"):
            gw = line.split(":")[1].strip()
        elif line.startswith("interface:"):
            iface = line.split(":")[1].strip()

    # Check for active VPN tunnels
    ifconfig_out = run_cmd(["ifconfig", "-l"])
    for ifn in ifconfig_out.split():
        if ifn.startswith("utun") or ifn.startswith("ppp") or ifn.startswith("ipsec"):
            vpn_active = True
            vpn_interfaces.append(ifn)

    # DNS Servers
    scutil_dns = run_cmd(["scutil", "--dns"])
    dns_servers = []
    for line in scutil_dns.splitlines():
        if "nameserver[" in line:
            parts = line.split(":", 1)
            if len(parts) > 1:
                srv = parts[1].strip()
                if srv and srv not in dns_servers:
                    dns_servers.append(srv)

    routes=[]
    if gw and iface:routes.append({'destination':'0.0.0.0/0','gateway':gw,'interface':iface})
    v6=run_cmd(['route','-n','get','-inet6','default'])
    v6_fields={line.strip().split(':',1)[0]:line.strip().split(':',1)[1].strip() for line in v6.splitlines() if ':' in line}
    if v6_fields.get('gateway'):routes.append({'destination':'::/0','gateway':v6_fields['gateway'],'interface':v6_fields.get('interface')})
    ports=run_cmd(['networksetup','-listallhardwareports'])
    interface_type='UNKNOWN'
    for port,device in re.findall(r'Hardware Port: ([^\n]+)\nDevice: ([^\n]+)',ports):
        if device.strip()!=iface:continue
        interface_type='WIFI' if port.strip().lower()=='wi-fi' else 'ETHERNET' if 'ethernet' in port.lower() else 'UNKNOWN'
    return {
        "routes":routes,"interface_type":interface_type,
        "active_interface": iface,
        "default_gateway_ip": gw,
        "dns_servers": dns_servers[:4],
        "vpn_active": None,
        "vpn_state_reason": "Tunnel presence alone does not prove an active corporate VPN",
        "vpn_interfaces": vpn_interfaces
    }

def get_gateway_diag():
    route_out = run_cmd(["route", "-n", "get", "default"])
    gw = "0.0.0.0"
    for line in route_out.splitlines():
        line = line.strip()
        if line.startswith("gateway:"):
            gw = line.split(":")[1].strip()
            break

    if gw == "0.0.0.0":
        return {"gateway_ip": "0.0.0.0", "reachable": None, "rtt_ms": None, "loss_pct": None}

    try:
        ping_res = subprocess.run(["ping", "-c", "1", "-t", "1", gw], capture_output=True, text=True)
        stdout = ping_res.stdout
        loss = 100.0
        rtt = None
        for line in stdout.splitlines():
            if "packet loss" in line:
                parts = line.split(",")
                for p in parts:
                    if "packet loss" in p:
                        loss = float(p.replace("packet loss", "").replace("%", "").strip())
            if "round-trip min/avg/max/stddev" in line or "round-trip min/avg/max" in line:
                stats = line.split("=")[1].strip().split("/")[1]
                rtt = float(stats)
        return {"gateway_ip": gw, "reachable": (loss < 100.0), "rtt_ms": rtt, "loss_pct": loss}
    except Exception:
        return {"gateway_ip": gw, "reachable": None, "rtt_ms": None, "loss_pct": None}

def get_dns_diag():
    t0 = time.monotonic()
    error = None
    try:
        # Bounded system resolver invocation, with no fallback that could turn
        # corporate NXDOMAIN into a public-host success.
        result = subprocess.run(["dscacheutil", "-q", "host", "-a", "name", corp_dns_host], capture_output=True, text=True, timeout=3)
        success = result.returncode == 0 and ("ip_address:" in result.stdout or "ipv6_address:" in result.stdout)
        if not success: error = "no_address_returned"
    except subprocess.TimeoutExpired:
        success = False; error = "timeout"
    return {"server_ip": None, "resolver_source": "OS resolver", "target_host": corp_dns_host,
            "success": success, "latency_ms": round((time.monotonic()-t0)*1000, 2), "error": error}

def get_wifi_diag():
    result = {"state":"unknown","connected":None,"ssid":None,"bssid":None,"signal_pct":None,
              "rssi_dbm":None,"noise_dbm":None,"snr_db":None,"channel":None,"radio_type":None,
              "tx_rate_mbps":None,"rx_rate_mbps":None,"band":None,"channel_width_mhz":None,
              "identity_state":"permission_required","limitation":"macOS CoreWLAN location authorization required to access active SSID/BSSID"}
    cache_dir = os.path.expanduser("~/.nawari/cache")
    try:
        os.makedirs(cache_dir, mode=0o700, exist_ok=True)
    except Exception:
        pass
    cache_file = os.path.join(cache_dir, "airport_cache.json")
    try:
        need_refresh = True
        if os.path.exists(cache_file):
            age = time.time() - os.path.getmtime(cache_file)
            if age < 120:
                need_refresh = False
        if need_refresh:
            tmp_script = f"umask 077 && system_profiler SPAirPortDataType -json > '{cache_file}.tmp' 2>/dev/null && mv -f '{cache_file}.tmp' '{cache_file}'"
            subprocess.Popen(["/bin/sh", "-c", tmp_script], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        data = {}
        if os.path.exists(cache_file):
            try:
                with open(cache_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
            except Exception:
                data = {}
        interfaces = [entry for section in data.get('SPAirPortDataType', []) for entry in section.get('spairport_airport_interfaces', [])]
        if not interfaces:
            result['limitation'] = 'WLAN inventory unavailable or refreshing'
            return result
        for interface in interfaces:
            current = interface.get('spairport_current_network_information')
            if not current:
                status = str(interface.get('spairport_status_information', '')).lower()
                if 'disconnected' in status or 'off' in status:
                    result.update(state='disconnected', connected=False)
                continue
            result.update(state='connected', connected=True, interface=interface.get('_name'))
            name = current.get('_name')
            # Only record SSID if genuine and unredacted by Apple CoreWLAN
            if name and str(name).lower() not in {'<redacted>', '<hidden>', 'redacted', 'null', 'none'}:
                result['ssid'] = name
                result['identity_state'] = 'available'
                result['limitation'] = None
            else:
                result['ssid'] = None
                result['identity_state'] = 'permission_required'
                result['limitation'] = 'macOS CoreWLAN location authorization required to access active SSID/BSSID'
            
            result['radio_type'] = current.get('spairport_network_phymode')
            result['security'] = current.get('spairport_security_mode')
            result['channel'] = current.get('spairport_network_channel')
            result['tx_rate_mbps'] = current.get('spairport_transmit_rate')
            pair = re.search(r'(-?\d+)\s*dBm\s*/\s*(-?\d+)\s*dBm', str(current.get('spairport_signal_noise', '')))
            if pair:
                result['rssi_dbm'] = int(pair[1])
                result['noise_dbm'] = int(pair[2])
                result['snr_db'] = int(pair[1]) - int(pair[2])
            
            # Genuine hardware BSSID only if explicitly provided by CoreWLAN (never guessed or inferred from ARP)
            summary = run_cmd(['ipconfig', 'getsummary', str(interface.get('_name', ''))])
            bssid = re.search(r'(?im)^\s*BSSID\s*:\s*((?:[0-9a-f]{2}:){5}[0-9a-f]{2})\s*$', summary)
            if bssid and bssid[1] not in {'00:00:00:00:00:00', '02:00:00:00:00:00'}:
                result['bssid'] = bssid[1].lower()
            else:
                result['bssid'] = None

            return result
    except Exception as e:
        result['limitation'] = f'WLAN inventory error: {e}'
    return result
    return result


def get_active_connections(max_samples=30):
    output=run_cmd(['lsof','-nP','-i','-FpcfnPT'])
    records=[];pid=None;process=None;entry=None
    for line in output.splitlines():
        if not line:continue
        field,text=line[0],line[1:]
        if field in {'p','f'} and entry is not None:
            records.append(entry);entry=None
        if field=='p':pid=int(text) if text.isdigit() else None
        elif field=='c':process=text
        elif field=='f':entry={'pid':pid,'process_name':process,'protocol':None,'socket':None,'state':None}
        elif entry is not None:
            if field=='P':entry['protocol']=text
            elif field=='n':entry['socket']=text
            elif field=='T' and text.startswith('ST='):entry['state']=text[3:]
    if entry is not None:records.append(entry)
    def address(value):
        if not value or ':' not in value:return value or None,None
        host,port=value.rsplit(':',1)
        return host.strip('[]'),int(port) if port.isdigit() else None
    connections=[];applications={}
    for record in records:
        if not record.get('socket') or record.get('protocol') not in {'TCP','UDP'}:continue
        endpoints=record['socket'].split('->',1)
        local,local_port=address(endpoints[0]);remote,remote_port=address(endpoints[1] if len(endpoints)>1 else None)
        connections.append({'pid':record['pid'],'process_name':record['process_name'],'local_address':local,
            'local_port':local_port,'remote_address':remote,'remote_port':remote_port,'protocol':record['protocol'],
            'state':record['state'],'interface':None,'fqdn':None,'dns_source':'unresolved','fqdn_confidence':None})
    connections.sort(key=lambda entry: (entry.get('state') != 'ESTABLISHED', entry.get('remote_address') is None))
    total=len(connections)
    for entry in connections[:max_samples]:
        name=entry['process_name']
        apps=applications.setdefault(name,{'application':name,'active_connections':0,'remote_ips':set()})
        if entry.get('state')=='ESTABLISHED':apps['active_connections']+=1
        if entry['remote_address']:apps['remote_ips'].add(entry['remote_address'])
    apps=[{'application':value['application'],'active_connections':value['active_connections'],'unique_remote_ips':len(value['remote_ips']),'correlated_fqdns':[]} for value in applications.values()]
    return {'active_count':sum(entry.get('state')=='ESTABLISHED' for entry in connections[:max_samples]),'observed_socket_count':total,'partial':total>max_samples,
            'sample_limit':max_samples,'scope':'Sockets visible to the collector OS account; listeners are not active application transactions',
            'applications':apps,'active_connections':connections[:max_samples]}

def get_service_tcp():
    t0 = time.time()
    ok = False
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.settimeout(0.4)
            ok = (s.connect_ex((corp_svc_host, corp_svc_port)) == 0)
    except Exception:
        ok = False
    lat_ms = (time.time() - t0) * 1000.0
    return {"service_host": corp_svc_host, "port": corp_svc_port, "connected": ok, "rtt_ms": None, "connect_duration_ms": round(lat_ms, 2) if ok else None, "attempt_duration_ms": round(lat_ms, 2)}

if action == "identity":
    print(json.dumps(get_endpoint_identity()))
elif action == "network":
    print(json.dumps(get_network_interfaces()))
elif action == "connections":
    print(json.dumps(get_active_connections()))
elif action == "gateway":
    print(json.dumps(get_gateway_diag()))
elif action == "dns":
    print(json.dumps(get_dns_diag()))
elif action == "wifi":
    print(json.dumps(get_wifi_diag()))
elif action == "service":
    print(json.dumps(get_service_tcp()))
elif action == "context":
    started=time.monotonic()
    context={"timestamp":int(time.time()),"network":get_network_interfaces(),"wifi":get_wifi_diag(),"connections":get_active_connections()}
    context["collector"]={"duration_ms":round((time.monotonic()-started)*1000,2)}
    print(json.dumps(context))
else:
    all_data = {
        "timestamp": int(time.time()),
        "identity": get_endpoint_identity(),
        "network": get_network_interfaces(),
        "gateway": get_gateway_diag(),
        "dns": get_dns_diag(),
        "wifi": get_wifi_diag(),
        "connections": get_active_connections(),
        "service": get_service_tcp(),
        "lifecycle": []
    }
    print(json.dumps(all_data))
PYTHON

