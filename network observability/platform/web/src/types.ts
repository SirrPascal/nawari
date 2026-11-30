export type Hop = { node: string; kind: 'observed_l3' | 'discovered_l2' | 'inferred' };
export type Observation = {
  record_id: string; asset_id: string; service_id: string | null;
  observed_at: number; received_at: number; expires_at: number;
  freshness: string; state: string; timestamp_quality: string;
  record: {
    payload_type: string; collection_outcome: string; observation_point_id: string;
    execution_context?: string; config_version: string; operation_id?: string;
    payload: {
      test_result?: string; total_ms?: number; phases?: Record<string, {state: string; duration_ms: number | null}>;
      interface?: string; gateway?: string; vpn?: string; effective_from?: string; effective_until?: string;
      hops?: Hop[]; source_kind?: string; event_class?: string; [key: string]: unknown;
    };
  };
};
export type Investigation = {
  schema_version: string;
  mode: string; generated_at: number; partial: boolean; next_offset: number | null;
  assets: { asset_id: string; name: string; site_id: string; routing_domain_id: string }[];
  operations: { service_id: string; operation_id: string; name: string; objective_ms: number; interval_ms: number;
    description?: string; proves?: string; cannot_prove?: string; baseline_group?: string }[];
  observations: Observation[];
  incidents: { incident_id: string; asset_id: string; service_id: string; opened_at: number; suspected_domain: string; state: string; revision: number }[];
  hypotheses: { asset_id: string; classification: string; confidence: string; evidence: string[]; statement: string }[];
  sources: { enrollment_id: string; observation_point_id: string; point_kind: string; asset_id: string; coverage: string; last_observed_at: number | null }[];
  outbox: { state: string; count: number }[];
  metric_catalogue: { name: string; definition: string; unit: string; aggregation: string; source: string }[];
  integration_status: Record<string, string>;
};

export type Metric = {
  metric_id: string; context_id: string; chart_id: string; dimension_id: string;
  display_name: string; description: string; units: string; semantics: string;
  plugin: string; module: string; update_every: number; first_seen: number;
  last_observed: number; collection_outcome: string; timestamp_quality: string;
  availability: string; retention_start: number; retention_end: number;
  source_api: string; section: string; catalogue_version: string;
};
export type MetricCatalogue = {
  schema_version: string; asset_id: string; total: number; partial: boolean; next_offset: number | null;
  metrics: Metric[]; section_counts: {section: string; availability: string; count: number}[];
  node: null | {node_name: string; agent_version: string; os_name: string; last_seen: number; status: string;
    api_generation: number; capabilities: {catalogue?: {contexts: number; charts: number; dimensions: number};
      network_connections?: {registered: boolean; access: string; evidence: string}}};
};
export type MetricHistory = {
  metric: Metric; samples: {time: number; value: number | null}[]; sample_count: number;
  aggregation: string; after: number; before: number; retention_start: number; retention_end: number;
  source_api: string; partial: boolean;
};

export function time(value: number) {
  return new Date(value * 1000).toLocaleTimeString([], {hour: '2-digit', minute: '2-digit', second: '2-digit'});
}

export type NetworkDevice = {
  device_id: string;
  name: string;
  device_role: string;
  site_id: string;
  routing_domain_id: string;
  management_ip?: string;
  vendor?: string;
  model?: string;
  zabbix_hostid?: string;
  health_status: 'healthy' | 'warning' | 'critical' | 'unreachable' | 'unknown';
  health_details?: Record<string, unknown>;
  last_seen_at: number;
  interfaces?: { interface_id: string; interface_name: string; interface_type: string; oper_status: string; ip_address?: string }[];
};

export type TopologyHop = {
  node: string;
  entity_id: string;
  kind: 'endpoint' | 'infrastructure';
  role: string;
  health?: string;
  relationship_class?: string;
  predicate?: string;
  confidence: number;
  provenance: string;
  attributes?: Record<string, unknown>;
};

export type EndpointTopology = {
  tenant: string;
  endpoint_id: string;
  primary_hostname: string;
  timestamp: number;
  hops: TopologyHop[];
  total_hops: number;
  access_layer?: TopologyHop;
};

export type BlastRadius = {
  tenant: string;
  target_device_id: string;
  target_device_name: string;
  target_device_role: string;
  health_status: string;
  direct_affected_endpoint_count: number;
  direct_affected_device_count: number;
  affected_endpoints: { endpoint_id: string; hostname: string; site_id: string; confidence: number; link_type: string; dependency_type: string }[];
  affected_downstream_devices: { device_id: string; name: string; device_role: string; health_status: string; confidence: number }[];
};

export type OverviewData = {
  tenant: string;
  generated_at: number;
  endpoints: {
    total: number;
    active_24h: number;
    conflicts: number;
    by_lifecycle: Record<string, number>;
    by_os: Record<string, number>;
  };
  devices: {
    total: number;
    healthy: number;
    warning: number;
    critical: number;
    unreachable: number;
    unknown: number;
    by_health: Record<string, number>;
    by_role: Record<string, number>;
  };
  incidents: {
    total_open: number;
    by_severity: Record<string, number>;
    recent: {
      incident_id: string;
      title: string;
      severity: number;
      suspected_domain: string;
      state: string;
      root_cause_entity_id: string | null;
      suspected_entity_name?: string | null;
      opened_at: number;
      updated_at: number;
    }[];
  };
  tests: {
    total: number;
    healthy: number;
    degraded: number;
    failing: number;
    tests: {
      test_id: string;
      name: string;
      target: string;
      type: string;
      status: string;
      avg_latency_ms: number | null;
      latency_label?: string;
      loss_pct: number | null;
    }[];
  };
  sites: {
    site_id: string;
    name: string;
    device_count: number;
    endpoint_count: number;
    status?: string;
  }[];
  zabbix: { status?: string; last_sync?: { status: string; finished_at: number } | null };
  mode?: string;
};

export type PersistentIncident = {
  incident_id: string;
  tenant: string;
  title: string;
  suspected_domain: string;
  severity: number;
  state: 'investigating' | 'mitigated' | 'resolved' | 'closed';
  root_cause_entity_id: string | null;
  affected_endpoints: string[];
  affected_infrastructure: string[];
  evidence_summary: string;
  confidence: number;
  evidence_category?: string;
  opened_at: number;
  updated_at: number;
  resolved_at: number | null;
  trace_id?: string | null;
  traceparent?: string | null;
};

export type DistributedTraceSummary = {
  trace_id: string;
  tenant: string;
  operation_name: string;
  service_name?: string;
  span_count: number;
  duration_ms: number;
  traceparent: string;
  status: string;
  created_at: number;
  storage: 'tempo_persistent' | 'in_memory_buffer';
};

export type IncidentObservationItem = {
  observation_id: string;
  tenant: string;
  incident_id: string;
  source: string;
  entity_id: string;
  title: string;
  severity: number;
  observed_at: number;
  details: Record<string, unknown>;
};

export type IncidentTimelineItem = {
  event_id: string;
  tenant: string;
  incident_id: string;
  event_time: number;
  event_type: string;
  description: string;
  data: Record<string, unknown>;
};

export type IncidentDossier = {
  incident: PersistentIncident;
  observations: IncidentObservationItem[];
  timeline: IncidentTimelineItem[];
  mode?: string;
};

export type SyntheticTest = {
  enabled?: boolean;
  execution_owner?: string | null;
  source_item_id?: string | null;
  test_id: string;
  name: string;
  target: string;
  test_type: 'network' | 'dns' | 'http' | 'path' | 'voice' | 'browser' | 'bgp';
  type?: string;
  protocol: string;
  interval_seconds: number;
  status: 'healthy' | 'degraded' | 'failing';
  assigned_agents?: string[];
  config?: Record<string, any>;
  metrics: {
    latency_ms: number;
    loss_pct?: number;
    jitter_ms?: number;
    dns_ms?: number;
    tcp_ms?: number;
    tls_ms?: number;
    ttfb_ms?: number;
  };
  target_objective_ms: number;
  latest_latency_ms?: number | null;
  latest_latency_label?: string;
  latest_loss_pct?: number | null;
  last_tested_at: number;
};

export type SyntheticTestResult = {
  timestamp: number;
  latency_ms: number | null;
  latency_label?: string;
  loss_pct: number | null;
  status: string;
};

export type SearchResults = {
  query: string;
  endpoints: { endpoint_id: string; primary_hostname: string; display_name: string; os_family: string; site_id: string }[];
  devices: { device_id: string; name: string; device_role: string; management_ip?: string; vendor?: string; model?: string; health_status: string; site_id: string }[];
  incidents: { incident_id: string; title: string; suspected_domain: string; severity: number; state: string; root_cause_entity_id: string | null }[];
  sites: string[];
};

export type AIDiagnosticHypothesis = {
  fault_domain: string;
  confidence: number;
  evidence_items: string[];
  root_cause_entity: string | null;
  reasoning: string;
};

export type AIDiagnosticReport = {
  incident_id: string;
  tenant: string;
  timestamp: number;
  top_hypothesis: AIDiagnosticHypothesis;
  all_hypotheses: AIDiagnosticHypothesis[];
  evidence_citations: { layer: string; entity_id: string; finding: string; details?: string }[];
  explanation: string;
  uncertainty_notes: string[];
  recommended_checks: string[];
  mode?: string;
};

export type EndpointRecord = {
  endpoint_id: string;
  tenant: string;
  primary_hostname: string;
  display_name: string;
  device_kind: string;
  os_family: string;
  os_version: string;
  site_id: string;
  routing_domain_id: string;
  trust_level: string;
  lifecycle_state: string;
  serial_number?: string;
  chassis_uuid?: string;
  mac_address?: string;
  first_seen_at: number;
  last_seen_at: number;
  updated_at: number;
  source_mappings?: { source_system: string; source_identifier: string; trust_level: string; last_seen_at: number }[];
  network_observations?: { interface_name: string; ip_address: string; mac_address?: string; ssid?: string; bssid?: string; observed_at: number }[];
  conflicts?: { conflict_id: string; conflict_type: string; status: string; detected_at: number; details: string }[];
};

export type EndpointExperience = {
  tenant: string;
  endpoint_id: string;
  hostname: string;
  status: 'connected' | 'healthy' | 'degraded' | 'failing' | 'stale' | 'unknown' | string;
  operating_state?: string;
  experience_score?: number | null; // Retired: All calculated health scores removed
  measured_channels_count?: number;
  total_channels_count?: number;
  telemetry_source?: string;
  source_host_id?: string;
  network_context: {
    active_interface: string;
    interface_type: string;
    ip_address: string;
    ipv6_address?: string;
    mac_address?: string;
    netmask?: string;
    gateway_ip?: string;
    ethernet?: { interface: string; state: string; media?: string }[];
    dns_resolvers: string[];
    vpn_active?: boolean;
  };
  wifi_metrics?: {
    identity_state?: string;
    interface?: string;
    connected?: boolean;
    ssid?: string;
    bssid?: string;
    bssid_privacy_note?: string;
    phy_mode?: string;
    radio_type?: string;
    channel?: string;
    security?: string;
    signal_quality_pct?: number;
    rssi_dbm?: number;
    noise_dbm?: number;
    snr_db?: number;
    tx_rate_mbps?: number;
    mcs_index?: number;
    state?: string;
    tested_at?: number;
    freshness_seconds?: number;
  };
  gateway_metrics?: {
    gateway_ip?: string;
    rtt_ms?: number | null;
    loss_pct?: number | null;
    reachable?: boolean | null;
    state?: string;
    tested_at?: number;
    freshness_seconds?: number;
    source_interface?: string | null;
    probe_type?: string;
    provenance?: string;
  };
  dns_metrics?: {
    server_ip?: string;
    target_host?: string;
    dns_lookup_ms?: number | null;
    latency_ms?: number | null;
    error?: string;
    success?: boolean | null;
    state?: string;
    tested_at?: number;
    freshness_seconds?: number;
  };
  service_metrics?: {
    service_host?: string;
    port?: number;
    connected?: boolean | null;
    tcp_connect_rtt_ms?: number | null;
    tcp_connect_ms?: number | null;
    state?: string;
    tested_at?: number;
    freshness_seconds?: number;
  };
  http_metrics?: {
    http_status?: number | null;
    http_ttfb_ms?: number | null;
    state?: string;
    tested_at?: number;
  } | null;
  latest_path_test?: {
    target?: string;
    rtt_ms?: number | null;
    packet_loss_pct?: number | null;
    status?: string;
    tested_at?: number;
  };
  netdata_agent?: {
    available?: boolean;
    status?: string;
    version?: string;
    type?: string;
    machine_guid?: string;
    mirrored_hosts?: string[];
  };
  generated_at?: number;
  dimensions?: Record<string, any>;
  observed_at?: number | null;
};

export type PathTestHop = {
  hop_id: string;
  run_id: string;
  tenant: string;
  test_id: string;
  hop_position: number;
  hop_ip: string | null;
  hostname: string | null;
  rtt_ms: number | null;
  probe_protocol: string;
  responded: boolean;
  node_type?: 'endpoint' | 'gateway' | 'router' | 'target' | 'nonresponsive';
};

export type PathTestRun = {
  run_id: string;
  tenant: string;
  test_id: string;
  agent_id: string;
  scheduled_at: number;
  state: string;
  status?: string;
  rtt_ms?: number;
  packet_loss_pct?: number;
  path_hops?: PathTestHop[];
  raw_metrics?: { source_ip?: string; egress_interface?: string; resolved_target_ip?: string; probe_protocol?: string; destination_reached?: boolean };
};

export type PathComparison = {
  tenant: string;
  run_a: { run_id: string; scheduled_at: number; target: string; rtt_ms?: number; packet_loss_pct: number; hop_count: number };
  run_b: { run_id: string; scheduled_at: number; target: string; rtt_ms?: number; packet_loss_pct: number; hop_count: number };
  path_diverged: boolean;
  max_latency_delta_ms: number;
  loss_delta_pct: number | null;
  hop_comparisons: {
    hop_position: number;
    hop_ip_a: string | null;
    hop_ip_b: string | null;
    rtt_ms_a: number | null;
    rtt_ms_b: number | null;
    delta_ms: number | null;
    ip_changed: boolean;
    responded_a: boolean;
    responded_b: boolean;
  }[];
};

export type SwitchportDetail = {
  tenant: string;
  device_id: string;
  port_name: string;
  description?: string;
  admin_status: string;
  oper_status: string;
  vlan_id?: number;
  voice_vlan_id?: number;
  port_mode: 'access' | 'trunk' | 'routed' | 'dynamic';
  speed_mbps?: number;
  duplex?: string;
  poe_enabled: boolean;
  poe_watts: number;
  stp_role?: string;
  stp_state?: string;
  input_errors: number;
  crc_errors: number;
  observed_at: number;
  learned_macs?: { mac_address: string; vlan_id: number; entry_type: string; last_seen_at?: number }[];
};

export type EndpointL2Attachment = {
  tenant: string;
  endpoint_id: string;
  switch_device_id: string;
  switch_name?: string;
  switch_model?: string;
  switch_management_ip?: string;
  switch_site_id?: string;
  switch_health_status?: string;
  switch_port_name: string;
  vlan_id?: number;
  mac_address: string;
  attachment_type: 'access_port' | 'wireless_ap' | 'transit_trunk' | 'unknown';
  confidence: number;
  provenance: string;
  first_seen_at: number;
  last_seen_at: number;
  details_json?: {
    speed_mbps?: number;
    duplex?: string;
    poe_enabled?: boolean;
    poe_watts?: number;
    stp_role?: string;
    stp_state?: string;
    crc_errors?: number;
    input_errors?: number;
    port_description?: string;
    port_mode?: string;
    switch_name?: string;
    total_macs_on_port?: number;
    uncertain_attachment?: boolean;
  };
};

export type ComplianceFinding = {
  finding_id: string;
  tenant: string;
  device_id: string;
  rule_id: string;
  rule_name: string;
  category: 'port_security' | 'spanning_tree' | 'storm_control' | 'management' | 'service_hygiene';
  severity: number;
  status: 'compliant' | 'non_compliant' | 'warning';
  interface_name?: string;
  observed_value?: string;
  expected_value?: string;
  evidence?: string;
  audited_at: number;
};

export type DeviceComplianceReport = {
  tenant: string;
  device_id: string;
  device_name?: string;
  device_model?: string;
  compliance_score: number;
  total_rules: number;
  compliant_count: number;
  non_compliant_count: number;
  warning_count: number;
  findings: ComplianceFinding[];
  audited_at: number;
};

export type LiveMapNode = {
  id: string;
  label: string;
  role: 'internet' | 'firewall' | 'vpn' | 'core_switch' | 'access_switch' | 'wlc' | 'wireless_ap' | 'endpoint' | 'workload';
  tier: number;
  ip_address?: string;
  mac_address?: string;
  vendor?: string;
  site_id?: string;
  health_status: 'healthy' | 'warning' | 'critical' | 'unreachable' | 'unknown';
  metrics?: {
    rtt_ms?: number;
    packet_loss_pct?: number;
    jitter_ms?: number;
    connected_clients?: number;
    active_ports?: number;
    poe_consumed_watts?: number;
    switchport?: string;
    vlan?: number;
    port?: number;
    telemetry_source?: string;
    cpu_util_pct?: number;
    temperature_c?: number;
  };
  has_recent_telemetry: boolean;
  warning_message?: string;
};

export type LiveMapEdge = {
  id: string;
  source: string;
  target: string;
  relationship_class: 'physical_infrastructure' | 'observed_network_path' | 'service_dependency';
  protocol: string;
  health: 'healthy' | 'degraded' | 'failing';
  latency_ms?: number;
  evidence?: string;
};

export type LiveMapSummaryKPIs = {
  network_availability: {
    devices_up: number;
    devices_total: number;
    label: string;
    percentage: number;
    status: string;
    provenance?: {
      source: string;
      measured_at: number;
      environment: string;
    };
  };
  internet_latency: {
    rtt_ms?: number | null;
    packet_loss_pct?: number | null;
    jitter_ms?: number | null;
    label: string;
    status: string;
    quality?: string;
    provenance?: {
      source: string;
      test_id?: string;
      target?: string;
      protocol?: string;
      measured_at: number;
      freshness_sec?: number;
      environment: string;
    };
  };
  gateway_latency?: {
    rtt_ms?: number | null;
    packet_loss_pct?: number | null;
    jitter_ms?: number | null;
    label: string;
    status: string;
    quality?: string;
    provenance?: {
      source: string;
      test_id?: string;
      target?: string;
      protocol?: string;
      measured_at: number;
      freshness_sec?: number;
      environment: string;
    };
  };
  application_latency?: {
    ttfb_ms?: number | null;
    total_ms?: number | null;
    http_status?: number | null;
    label: string;
    status: string;
    provenance?: {
      source: string;
      test_id?: string;
      target?: string;
      protocol?: string;
      measured_at: number;
      environment: string;
    };
  };
  wifi_clients: {
    total_clients: number;
    ap_count: number;
    label: string;
    status: string;
    provenance?: {
      source: string;
      measured_at: number;
      environment: string;
    };
  };
  container_workloads: {
    running_workloads: number;
    label: string;
    status: string;
    provenance?: {
      source: string;
      measured_at: number;
      environment: string;
    };
  };
};

export type LiveNetworkMapResponse = {
  mode?: string;
  tenant: string;
  summary_kpis: LiveMapSummaryKPIs;
  nodes: LiveMapNode[];
  edges: LiveMapEdge[];
  relationship_classes: {
    class: 'physical_infrastructure' | 'observed_network_path' | 'service_dependency';
    title: string;
    count: number;
    style: 'solid' | 'dashed' | 'dotted';
    color: string;
  }[];
  generated_at: number;
};

export type TelemetryHealthResponse = {
  loki_diagnostics?: { status: string; discarded_samples_total: number };
  tenant: string;
  pipeline_status: string;
  mimir_ready: boolean;
  loki_ready: boolean;
  alloy_ready: boolean;
  total_synthetic_runs: number;
  runs_last_24h: number;
  last_telemetry_at?: number;
  checked_at: number;
};

// -----------------------------------------------------------------------------
// Cisco Interface Telemetry & 64-bit Counters
// -----------------------------------------------------------------------------
export type InterfaceTrafficPoint = {
  measured_at: number;
  in_octets: number;
  out_octets: number;
  in_mbps: number;
  out_mbps: number;
  in_utilization_pct: number;
  out_utilization_pct: number;
  in_errors: number;
  out_errors: number;
  in_discards: number;
  out_discards: number;
  speed_mbps: number;
  oper_status: string;
  admin_status: string;
};

export type DeviceTrafficHistoryResponse = {
  tenant: string;
  device_id: string;
  ports: Record<string, InterfaceTrafficPoint[]>;
  summary: {
    total_ports: number;
    active_ports: number;
    aggregate_in_mbps: number;
    aggregate_out_mbps: number;
    recent_errors: number;
    recent_discards: number;
  };
  mode?: string;
};

export type DeviceNeighbor = {
  neighbor_id: string;
  local_port: string;
  remote_device: string;
  remote_port: string;
  remote_ip: string;
  remote_platform: string;
  protocol: 'LLDP' | 'CDP';
  discovered_at: number;
};

export type DeviceNeighborsResponse = {
  tenant: string;
  device_id: string;
  neighbors: DeviceNeighbor[];
  total: number;
  mode?: string;
};

export type DeviceEvent = {
  event_id: string;
  title: string;
  severity: number; // 1-5
  source: 'zabbix_trigger' | 'snmp_trap' | 'syslog' | 'netdata_alarm';
  status: 'active' | 'resolved';
  occurred_at: number;
  details?: Record<string, unknown>;
};

export type DeviceEventsResponse = {
  tenant: string;
  device_id: string;
  events: DeviceEvent[];
  total: number;
  mode?: string;
};

// -----------------------------------------------------------------------------
// Evidence-Based Fault Localization Engine (Cloud-Network-Monitor model)
// -----------------------------------------------------------------------------
export type FaultCandidateSegment = {
  segment_id: string;
  name: string;
  segment_type: 'edge_access' | 'core_link' | 'gateway_transit' | 'wan_circuit' | 'internet_transit' | 'service_link';
  source_node: string;
  target_node: string;
  suspicion_score: number;
  exoneration_score: number;
  net_rank_score: number;
  classification: 'observed' | 'supported_inference' | 'candidate_hypothesis' | 'inconclusive';
  is_indistinguishable: boolean;
  supporting_failing_paths: string[];
  contradicting_healthy_paths: string[];
};

export type FaultLocalizationRun = {
  run_id: string;
  tenant: string;
  incident_id?: string;
  analyzed_at: number;
  total_paths: number;
  degraded_paths: number;
  healthy_paths: number;
  classification: 'network_link_failure' | 'dual_hypothesis_ambiguity' | 'application_outage_decoupled' | 'edge_access_impairment' | 'nominal_healthy';
  candidate_segments: FaultCandidateSegment[];
  uncertainty_note?: string;
  evidence_summary: string;
};

export type FaultLocalizationRunsResponse = {
  tenant: string;
  runs: FaultLocalizationRun[];
  total: number;
  mode?: string;
};

// -----------------------------------------------------------------------------
// Platform Resilience & Monitoring Scorecard (MonZphere & StreamPulse models)
// -----------------------------------------------------------------------------
export type MonitoringScorecard = {
  tenant: string;
  total_hosts: number;
  unsupported_items_count: number;
  stale_polling_hosts_count: number;
  hosts_missing_triggers_count: number;
  telemetry_pipeline_status: 'nominal' | 'degraded' | 'failing';
  mimir_samples_per_sec: number;
  loki_log_streams: number;
  generated_at: number;
};

export type ContainerWorkload = {
  container_id: string;
  names: string;
  image: string;
  status: string;
  uptime_seconds: number;
  ports: string;
  is_healthy: boolean;
};

export type PlatformResilience = {
  tenant: string;
  database_type: 'postgresql' | 'sqlite' | 'unverified';
  verification_scope?: string;
  last_snapshot_timestamp: number | null;
  backup_schedule_status: 'active' | 'warning' | 'stale' | 'unverified';
  last_verified_rto_seconds: number | null;
  measured_rpo_seconds: number | null;
  restoration_test_status: 'verified_pass' | 'untested' | 'failed' | 'not_measured' | 'schema_exercise_passed';
  resilience_score_pct: number | null;
  evaluated_at: number;
};

export type AIInvestigationTrace = {
  trace_id: string;
  tenant: string;
  investigation_id: string;
  target_entity_id: string;
  target_type: string;
  model_name: string;
  duration_ms: number;
  status: string;
  tool_calls: string[];
  tokens_prompt: number;
  tokens_completion: number;
  cost_estimate_usd: number;
  evidence_ids: string[];
  traceparent: string;
  created_at: number;
};

// -----------------------------------------------------------------------------
// Netdata Live Agent & Parent Telemetry (v2.12.3 Discovery & MCP Integration)
// -----------------------------------------------------------------------------
export type NetdataNodeInfo = {
  hostname: string;
  node_id: string;
  machine_guid: string;
  agent_version: string;
  os_name: string;
  cores: number;
  ram_total_gb: number;
  disk_total_gb: number;
};

export type NetdataCloudInfo = {
  claimed: boolean;
  available: boolean;
  streams_to?: string;
};

export type NetdataDatabaseEngineInfo = {
  mode: string;
  disk_quota_mb: number;
  page_cache_mb: number;
  charts_count: number;
  metrics_count: number;
};

export type NetdataKPIs = {
  cpu_utilization_pct: number | null;
  ram_used_gb: number | null;
  ram_available_gib?: number | null;
  net_in_mbps: number | null;
  net_out_mbps: number | null;
  disk_used_gib?: number | null;
  network_interface?: string;
  active_alarm_count: number | null;
  max_anomaly_rate_pct: number;
};

export type NetdataAlarm = {
  alarm_id: string;
  name: string;
  chart: string;
  status: 'normal' | 'warning' | 'critical';
  family?: string;
  info?: string;
  value?: number;
  units?: string;
  last_updated?: number;
};

export type NetdataAnomaly = {
  anomaly_rate_pct: number;
  metric_context: string;
  dimension: string;
  samples: number;
  anomalous_samples: number;
};

export type NetdataLiveTelemetryResponse = {
  status: 'connected' | 'unavailable' | 'stale' | 'unknown';
  source_host_id?: string;
  interfaces?: { name: string; stable_id?: string | null; addresses?: string[]; operational_state?: string; mtu?: number | null; in_bps?: number | null; out_bps?: number | null; in_errors?: number | null; out_errors?: number | null; negotiated_link_speed_bps?: number | null; type?: string; in_utilization_pct?: number | null; out_utilization_pct?: number | null }[];
  filesystems?: { fsname?: string; fstype?: string; bytes?: { used?: number; free?: number; total?: number; pused?: number } }[];
  cpu_per_core_pct?: (number | null)[];
  swap?: {total_bytes: number; used_bytes: number; free_bytes: number; utilization_pct: number | null} | null;
  process_count?: number | null;
  processes?: {id: string; pid: number; name: string; executable: string; resident_bytes: number; cpu_pct_one_core: number | null}[];
  lifecycle?: {boot_at?: number | null; last_sleep_at?: number | null; last_wake_at?: number | null; scope?: string};
  disk_io?: {id: string; name: string; sample_window_seconds?: number; read_bytes_per_second: number | null; write_bytes_per_second: number | null; read_iops: number | null; write_iops: number | null; read_latency_ms: number | null; write_latency_ms: number | null}[];
  observations?: Record<string, { item_id: string; host_id: string; unit: string | null; value: unknown; state: string; observed_at: number | null; age_seconds: number | null; error: string | null; value_type?: string }>;
  telemetry_source?: 'netdata' | 'zabbix_agent2' | string;
  message?: string;
  endpoint_id?: string;
  node?: NetdataNodeInfo;
  cloud?: NetdataCloudInfo;
  database_engine?: NetdataDatabaseEngineInfo;
  kpis?: NetdataKPIs;
  series?: {
    cpu: { time: number; user_pct: number; system_pct: number; total_pct: number }[];
    ram: { time: number; used_mb: number; free_mb: number }[];
    network: { time: number; in_kbps: number; out_kbps: number }[];
  };
  alarms?: NetdataAlarm[];
  anomalies?: NetdataAnomaly[];
  ml_info?: {
    enabled: boolean;
    training_window_hours: number;
    kmeans_iterations: number;
    anomaly_threshold: number;
  };
  queried_at?: number;
  mode?: string;
};
