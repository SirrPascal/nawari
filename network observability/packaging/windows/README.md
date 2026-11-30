# Nawari Windows Endpoint Agent (x64)

The **Nawari Windows Endpoint Agent** provides end-to-end Digital Employee Experience (DEX) and network troubleshooting telemetry. It combines **official Zabbix Agent 2 version 7.4.16** for standard system monitoring with custom **Nawari Network Diagnostics** for edge network path analysis.

---

## Architecture Overview

```
                      +---------------------------------------+
                      |       Windows Endpoint (x64)          |
                      +---------------------------------------+
                                          |
                      +---------------------------------------+
                      |     Zabbix Agent 2 (v7.4.16) Service   |
                      |   - CPU, RAM, Disk, Basic Interfaces  |
                      |   - Persistent Offline SQLite Buffer  |
                      |   - Active Checks (TCP 10051)         |
                      +---------------------------------------+
                                          |
                        UserParameters: nawari.nem.*
                                          |
                      +---------------------------------------+
                      |      Nawari Network Diagnostics       |
                      |  - PowerShell Probe & Go Collector    |
                      |  - Gateway RTT & Packet Loss (ICMP)   |
                      |  - DNS Corporate & Public Timing      |
                      |  - Wi-Fi RF (RSSI dBm, Band, Channel) |
                      |  - VPN Tunnel & Route Metrics         |
                      |  - Corporate AD/LDAP Service Test     |
                      |  - M365 Teams & Outlook Handshake     |
                      |  - Correlated DNS Client Cache Sockets|
                      +---------------------------------------+
                                          |
                      Active Checks via TCP 10051 (Zero Inbound Open Ports)
                                          v
                      +---------------------------------------+
                      |     Central Nawari Server (10.2.1.58) |
                      |    - Zabbix Server 7.4                |
                      |    - Template Windows Endpoint Exp.   |
                      |    - Nawari Grafana DEX Dashboards    |
                      +---------------------------------------+
```

---

## Deployment Options

### Option A: Unified Standalone MSI (Recommended)
A single, self-contained MSI installer containing the official Zabbix Agent 2 v7.4.16 binaries, the compiled Go diagnostics collector, the PowerShell probe, pre-configured offline spool, and Windows Service registration.

- **Installer:** `dist/Nawari-Endpoint-Agent-Windows-x64-7.4.16.msi`
- **Silent Install Command:**
  ```powershell
  msiexec.exe /i "Nawari-Endpoint-Agent-Windows-x64-7.4.16.msi" /qn /norestart
  ```
- **Build from Source:**
  ```bash
  ./build/build-nawari-msi.sh
  ```

### Option B: Automated Scripted Overlay on Official Vendor MSI
Installs the official vendor MSI silently, then deploys Nawari diagnostics scripts and includes configuration into `zabbix_agent2.d\`.

- **Prerequisites:** Official MSI in `upstream/zabbix_agent2-7.4.16-windows-amd64-openssl.msi`
- **Execution (Run as Administrator):**
  ```powershell
  powershell.exe -ExecutionPolicy Bypass -File .\Install-NawariWindowsAgent.ps1 -ZabbixServer "10.2.1.58" -ServerActive "10.2.1.58:10051"
  ```
- **Verification:**
  ```powershell
  powershell.exe -ExecutionPolicy Bypass -File .\Install-NawariWindowsAgent.ps1 -VerifyOnly
  ```

---

## Collected Telemetry & Troubleshooting Value

| Metric Category | Specific Metrics | Troubleshooting Value |
| :--- | :--- | :--- |
| **Network Context** | Active interface, primary IP, default gateway IP, interface type (WIFI/ETHERNET/VPN) | Identifies the physical route out of the laptop |
| **Gateway Quality** | ICMP reachability, RTT (ms), packet loss (%) | Discloses local edge Wi-Fi / LAN congestion or switch failure |
| **DNS Resolution** | Internal domain status & latency, public internet resolution time | Immediately differentiates DNS failure from loss of Internet |
| **Wi-Fi RF Health** | Signal quality (%), RSSI (dBm), Radio type (802.11ax/ac), Channel, Band (2.4/5/6 GHz), Link rate (Mbps) | Detects weak AP coverage, co-channel interference, or sticky client issues |
| **VPN Tunnels** | VPN adapter presence, tunnel status, interface aliases | Detects corporate VPN disconnects and split-tunnel misconfigurations |
| **Service Assurance** | Corporate AD/LDAP (10.2.1.10:389), Microsoft Teams (443), Microsoft Outlook (443) | Measures actual employee application handshake latency |
| **Hardware Identity** | Computer name, OS build, native architecture, chassis UUID, Intune device ID | Resolves exact machine model and inventory anchor without manual naming |

---

## Zabbix Server Integration

- **Template:** `templates/Template_Nawari_Windows_Endpoint_Experience.yaml`
- **Auto-Registration:** Triggers automatically when `HostMetadata` contains `nawari.endpoint.windows.x64`.
- **Master Active Item:** `nawari.nem.all` (60s interval). All sub-metrics are parsed via low-overhead JSONPath dependent items.
- **Persistent Buffer:** Spools up to 24 hours of telemetry locally in `buffer.db` if the endpoint goes offline, travels, or drops Wi-Fi.
