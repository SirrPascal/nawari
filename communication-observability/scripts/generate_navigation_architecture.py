#!/usr/bin/env python3
"""
scripts/generate_navigation_architecture.py

Generates:
docs/dashboards/dashboard-navigation-architecture.md
"""

from pathlib import Path


def main():
    root = Path(__file__).resolve().parent.parent
    lines = []
    lines.append("# Nawari Progressive Drill-Down Navigation Architecture")
    lines.append("")
    lines.append("**Architecture Standard:** 4-Tier Progressive Observability Model")
    lines.append(
        "**Principle:** **One Operational Entry Point → Domain Overview → Technology Deep-Dive → Component Diagnostics**"
    )
    lines.append("")
    lines.append("---")
    lines.append("")
    lines.append("## 1. The 4-Tier Progressive Drill-Down Model")
    lines.append("")
    lines.append("```mermaid")
    lines.append("flowchart TD")
    lines.append('    subgraph Tier1["Tier 1: Enterprise Executive Overview"]')
    lines.append(
        '        EXEC["Enterprise Executive Overview (Home)<br/>Global Station SLA | P1/P2 Incidents | Service Tier Health"]'
    )
    lines.append("    end")
    lines.append("")
    lines.append('    subgraph Tier2["Tier 2: Domain Operational Overviews"]')
    lines.append(
        '        NET_OPS["Network Operations Overview<br/>Core Devices | Interfaces | Topology"]'
    )
    lines.append(
        '        COMM_OPS["Communication Services Overview<br/>Avaya Core | Carrier SIP | Active Calls"]'
    )
    lines.append("    end")
    lines.append("")
    lines.append('    subgraph Tier3["Tier 3: Technology Deep-Dives"]')
    lines.append('        WAN["WAN, Path & Outstations<br/>Hub Latency | Hops | Edge Spool"]')
    lines.append(
        '        ENDP["Endpoint & User Experience<br/>Fleet Health | Forensic Laptop | Probes"]'
    )
    lines.append(
        '        SVC_INC["Network Services & Incidents<br/>SLA/SLO | MTTR | Baselines | Actions"]'
    )
    lines.append(
        '        AVAYA["Avaya Infrastructure & Signaling<br/>SBCE | ASM | CM | G450 | SIP Ladders"]'
    )
    lines.append(
        '        VOICE_QC["Voice Quality & Contact Centre<br/>Synthetic MOS | RTP Loss | CMS | WFO"]'
    )
    lines.append(
        '        CORR["Cross-Domain Correlation<br/>Voice vs Wi-Fi | Root Cause Hypotheses"]'
    )
    lines.append("    end")
    lines.append("")
    lines.append('    EXEC -->|"Click Network Domain"| NET_OPS')
    lines.append('    EXEC -->|"Click Voice Domain"| COMM_OPS')
    lines.append('    EXEC -->|"Click Active Incidents"| SVC_INC')
    lines.append("")
    lines.append('    NET_OPS -->|"Drill down into WAN/Outstation"| WAN')
    lines.append('    NET_OPS -->|"Drill down into Laptops/Users"| ENDP')
    lines.append('    NET_OPS -->|"Drill down into Business SLAs"| SVC_INC')
    lines.append("")
    lines.append('    COMM_OPS -->|"Drill down into Avaya Hardware/SIP"| AVAYA')
    lines.append('    COMM_OPS -->|"Drill down into Call Quality/CMS"| VOICE_QC')
    lines.append('    COMM_OPS -->|"Drill down into Wi-Fi Correlation"| CORR')
    lines.append("```")
    lines.append("")
    lines.append("---")
    lines.append("")
    lines.append("## 2. Granular Drill-Down Navigation Pathways & Parameters")
    lines.append("")
    lines.append("### Pathway 1: Executive → Network Domain → Outstation / WAN Hop")
    lines.append(
        "1. **Starting Point:** `Enterprise Executive Overview` (`nawari-enterprise-overview`)"
    )
    lines.append(
        "   - Operator observes degraded station in *Regional Health Trends* (e.g. Mombasa MBA or London LHR)."
    )
    lines.append(
        "2. **Step 1 Drill-Down:** Click data link on the station metric → Opens `WAN, Path & Outstation Observability` (`nawari-wan-path-outstation`)."
    )
    lines.append("   - *Parameters Passed:* `var-site=MBA`, `from=now-1h`, `to=now`.")
    lines.append(
        "3. **Step 2 Drill-Down:** Operator identifies high packet loss on Hop 4 of the directional path."
    )
    lines.append("   - *Parameters Passed:* `var-endpoint=MBA-GW-01`, `var-target=HQ-DC-GW-01`.")
    lines.append("")
    lines.append("### Pathway 2: Executive → Network Domain → Interface Port Congestion")
    lines.append(
        "1. **Starting Point:** `Network Operations Overview` (`nawari-network-operations`)"
    )
    lines.append(
        "   - Operator notices high link utilization in the *Core Infrastructure Devices* summary table."
    )
    lines.append("2. **Step 1 Drill-Down:** Click on the device name (e.g. `core-gw-01`).")
    lines.append(
        "   - *Action:* Automatically un-collapses the *Interface Health & Link Traffic* row."
    )
    lines.append(
        "   - *Parameters Passed:* `var-group=Core Network`, `var-host=core-gw-01`, `var-interface=All`."
    )
    lines.append(
        "3. **Step 2 Forensic Action:** Filter to affected uplink (e.g. `GigabitEthernet0/0/1`) to inspect 64-bit discards, CRC errors, and throughput."
    )
    lines.append("")
    lines.append("### Pathway 3: Executive → Communication Domain → Avaya Appliance Failure")
    lines.append(
        "1. **Starting Point:** `Communication Services Overview` (`nawari-comm-overview`)"
    )
    lines.append(
        "   - Operator notices Avaya Session Manager (ASM) signaling entity in *Degraded* state."
    )
    lines.append(
        "2. **Step 1 Drill-Down:** Click on the ASM status gauge → Opens `Avaya Infrastructure & Signaling` (`nawari-avaya-infrastructure`)."
    )
    lines.append(
        "   - *Parameters Passed:* Preserves time range, navigates directly to the *Session Manager - ASM* row."
    )
    lines.append(
        "3. **Step 2 Forensic Action:** Inspect SIP transaction rate drop, JVM heap memory, and entity link latencies."
    )
    lines.append("")
    lines.append("### Pathway 4: End-User Complaint → Endpoint Fleet → Single Laptop Forensic")
    lines.append(
        "1. **Starting Point:** `Endpoint & User Experience` (`nawari-endpoint-experience`)"
    )
    lines.append(
        "   - Operator reviews the *Top Degraded Endpoints* table and spots `Jimmy_Laptop` reporting 20% gateway loss."
    )
    lines.append("2. **Step 1 Drill-Down:** Click on `Jimmy_Laptop` in the table.")
    lines.append("   - *Parameters Passed:* `var-endpoint=Jimmy_Laptop`, `from=now-1h`, `to=now`.")
    lines.append(
        "3. **Step 2 Forensic Action:** The *Forensic Endpoint Investigation* row displays Jimmy's Wi-Fi RSSI (88%), gateway RTT (5.2ms), corporate DNS status, and recent Windows EventLog 1074 lifecycle events."
    )
    lines.append("")
    lines.append("### Pathway 5: Poor Call Audio → Voice Quality → Cross-Domain Root Cause")
    lines.append(
        "1. **Starting Point:** `Voice Quality & Contact Centre` (`nawari-voice-contact-centre`)"
    )
    lines.append(
        "   - Operator notices synthetic MOS dropping below 3.5 in the *Voice Intelligence & Synthetic Testing* row."
    )
    lines.append(
        "2. **Step 1 Drill-Down:** Click *Correlate with Network Telemetry* link → Opens `Cross-Domain Correlation & Operations` (`nawari-voice-correlation`)."
    )
    lines.append(
        "3. **Step 2 Root-Cause Identification:** Side-by-side time series reveals that jitter spiked at the exact minute the local access point experienced RF packet retransmissions, exonerating carrier SIP trunks."
    )
    lines.append("")
    lines.append("---")
    lines.append("")
    lines.append("## 3. Top-Level Header Navigation Matrix")
    lines.append("")
    lines.append(
        "Every consolidated dashboard includes standard header navigation pills at the top right of the viewport:"
    )
    lines.append("")
    lines.append("| Navigation Link | Target Dashboard UID | Purpose |")
    lines.append("|---|---|---|")
    lines.append(
        "| **Home (Executive)** | `nawari-enterprise-overview` | Return to global Tier 1 executive dashboard |"
    )
    lines.append(
        "| **Network Ops** | `nawari-network-operations` | Jump to Tier 2 Network Operations Overview |"
    )
    lines.append(
        "| **WAN & Outstations** | `nawari-wan-path-outstation` | Jump to WAN and outstation latency telemetry |"
    )
    lines.append(
        "| **Endpoints & Users** | `nawari-endpoint-experience` | Jump to laptop fleet and user experience monitoring |"
    )
    lines.append(
        "| **Services & SLA** | `nawari-network-services-assurance` | Jump to business services, SLOs, and incidents |"
    )
    lines.append(
        "| **Voice Overview** | `nawari-comm-overview` | Jump to Tier 2 Communication Services Overview |"
    )
    lines.append(
        "| **Avaya Infrastructure** | `nawari-avaya-infrastructure` | Jump to Avaya appliances and SIP trunk ladders |"
    )
    lines.append(
        "| **Voice Quality & CC** | `nawari-voice-contact-centre` | Jump to synthetic MOS, CMS queues, and WFO recording |"
    )
    lines.append(
        "| **Cross-Domain Correlation** | `nawari-voice-correlation` | Jump to cross-domain voice/network correlation |"
    )
    lines.append("| **Browse All** | `/dashboards` | Open Grafana folder browser |")
    lines.append("")
    lines.append("---")
    lines.append("")
    lines.append("## 4. Variable Inheritance and Context Preservation Standard")
    lines.append("")
    lines.append(
        "To ensure seamless investigations without losing context, all data links conform to the following schema:"
    )
    lines.append("```")
    lines.append(
        "/d/${__dashboard.uid}/${__dashboard.slug}?var-group=${__data.fields.group}&var-host=${__data.fields.host}&from=${__from}&to=${__to}"
    )
    lines.append("```")
    lines.append("Key rules enforced:")
    lines.append("1. **Time Range Preservation:** Always inherit `${__from}` and `${__to}`.")
    lines.append(
        "2. **Device Identity Passing:** When clicking a device row or stat card, pass `var-host=${__data.fields.host}`."
    )
    lines.append(
        "3. **Interface Identity Passing:** When clicking an interface row, pass `var-interface=${__data.fields.interface}`."
    )
    lines.append(
        "4. **Endpoint Identity Passing:** When clicking an endpoint row, pass `var-endpoint=${__data.fields.endpoint}`."
    )

    (root / "docs/dashboards/dashboard-navigation-architecture.md").write_text(
        "\n".join(lines), encoding="utf-8"
    )
    print("Generated docs/dashboards/dashboard-navigation-architecture.md")


if __name__ == "__main__":
    main()
