import React from 'react';
import { EmptyState } from '../components/EmptyState';
import { useInvestigation } from '../context/InvestigationContext';

interface UnconfiguredModuleProps {
  moduleKey: string;
}

const MODULE_DEFINITIONS: Record<
  string,
  {
    title: string;
    icon: string;
    description: string;
    prerequisites: string[];
  }
> = {
  internet: {
    title: 'Internet Insights & Global ISP Outages',
    icon: '🌐',
    description:
      'Provides macro-level visualization of global internet service provider (ISP), transit provider, and SaaS provider outages affecting enterprise routes.',
    prerequisites: [
      'BGP routing table feeds from multiple autonomous system (AS) transit peers',
      'Continuous synthetic probes to top SaaS endpoints across multiple geographic regions',
      'Configured AS-path telemetry collectors on perimeter border gateways',
    ],
  },
  wan: {
    title: 'WAN Insights & Overlay Optimization',
    icon: '🔄',
    description:
      'Predicts and detects degradation across multi-cloud SD-WAN overlays, MPLS circuits, and site-to-site IPsec tunnels.',
    prerequisites: [
      'Cisco Catalyst SD-WAN / VeloCloud / Silver Peak API or telemetry collector integration',
      'Per-tunnel jitter, packet loss, and forward error correction (FEC) telemetry streaming',
      'Site-to-site overlay routing table synchronization',
    ],
  },
  traffic: {
    title: 'Traffic Insights & Flow Telemetry',
    icon: '📈',
    description:
      'Analyzes volumetric flow telemetry across internal VLANs, WAN links, and internet egress to identify top talkers and unexpected protocol spikes.',
    prerequisites: [
      'NetFlow v9, IPFIX, or sFlow exporter configured on core and edge network switches',
      'Flow collector daemon listening on port 2055 / 6343 with high-throughput buffering',
      'VLAN and subnet IP-to-business-unit mapping tables',
    ],
  },
  cloud: {
    title: 'Cloud Insights & Interconnect Telemetry',
    icon: '☁️',
    description:
      'Observes hybrid cloud connectivity, AWS DirectConnect, Azure ExpressRoute, and Google Cloud Interconnect latency and egress bottlenecks.',
    prerequisites: [
      'Read-only cloud IAM integration with CloudWatch, Azure Monitor, or GCP Cloud Monitoring',
      'VPC Flow Logs streaming to object storage or analytical pipeline',
      'Virtual Private Gateway and Transit Gateway route tables',
    ],
  },
  'connected-devices': {
    title: 'Connected Devices & LAN Discovery',
    icon: '📱',
    description:
      'Discovers unmanaged IoT devices, IP phones, printers, and guest devices via ARP, DHCP snooping, and switch forwarding database (FDB) tables.',
    prerequisites: [
      'SNMP Bridge-MIB FDB forwarding table polling on access switches',
      'DHCP server lease file log tailing or IPAM database connector',
      '802.1X RADIUS authentication accounting session stream',
    ],
  },
  'alerts/rules': {
    title: 'Alert Rule Engine Configuration',
    icon: '🔔',
    description:
      'Configure deterministic and anomaly-based alerting policies, threshold durations, notification channels, and suppression schedules.',
    prerequisites: [
      'Operator administrative role authorization',
      'Configured notification webhooks (Slack, PagerDuty, Microsoft Teams)',
      'Baseline metric training period (minimum 7 days of continuous collection)',
    ],
  },
  dashboards: {
    title: 'Executive Dashboards & Scheduled Reports',
    icon: '📑',
    description:
      'Custom KPI dashboards and PDF operational reports aggregating SLAs, MTTR, site availability, and endpoint experience.',
    prerequisites: [
      'Grafana or custom dashboard integration enablement',
      'Configured SMTP or reporting delivery service',
    ],
  },
};

export const UnconfiguredModulePage: React.FC<UnconfiguredModuleProps> = ({ moduleKey }) => {
  const { navigate } = useInvestigation();
  const config = MODULE_DEFINITIONS[moduleKey] || {
    title: `${moduleKey.toUpperCase()} Observability Module`,
    icon: '📡',
    description: 'This operational observability capability requires specific telemetry inputs to be configured.',
    prerequisites: ['Active telemetry collector integration for this domain'],
  };

  return (
    <div className="unconfigured-module-page">
      <div className="page-header">
        <div>
          <p className="eyebrow">Enterprise Module Status</p>
          <h1>{config.title}</h1>
        </div>
      </div>

      <EmptyState
        title={config.title}
        icon={config.icon}
        description={config.description}
        prerequisites={config.prerequisites}
        suggestedAction={{
          label: 'View Monitored Devices & Health',
          onClick: () => navigate('devices', 'inventory'),
        }}
      />
    </div>
  );
};
