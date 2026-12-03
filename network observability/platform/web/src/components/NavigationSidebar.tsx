import React, { useState } from 'react';
import { useInvestigation } from '../context/InvestigationContext';

interface SubItem {
  id: string;
  label: string;
}

interface NavSection {
  id: string;
  label: string;
  icon: string;
  badge?: string;
  badgeType?: 'active' | 'warning' | 'info' | 'dimmed';
  subItems?: SubItem[];
}

const NAV_SECTIONS: NavSection[] = [
  { id: 'overview', label: 'Overview', icon: '📊', subItems: [
    { id: 'enterprise', label: 'Enterprise Health' }, { id: 'assurance', label: 'Business Services' }, { id: 'map', label: 'Global Service Map' }] },
  { id: 'synthetics', label: 'Service Assurance', icon: '⚡', subItems: [
    { id: 'service-assurance', label: 'Applications & Results' }, { id: 'http', label: 'FQDN Quality' }, { id: 'tests', label: 'Test History' }] },
  { id: 'endpoints', label: 'Digital Employee Experience', icon: '💻', subItems: [
    { id: 'inventory', label: 'Endpoints & Connections' }, { id: 'experience', label: 'Browser Experience' }, { id: 'path', label: 'Network Paths' }] },
  { id: 'devices', label: 'Network Infrastructure', icon: '🖧', subItems: [
    { id: 'inventory', label: 'Device Inventory' }, { id: 'discovery', label: 'Network Discovery' }, { id: 'topology', label: 'Topology' }, { id: 'wan', label: 'WAN' },
    { id: 'traffic', label: 'Traffic' }, { id: 'internet', label: 'Internet' }] },
  { id: 'communications', label: 'Communications', icon: '📞', subItems: [
    { id: 'teams', label: 'Microsoft Teams' }, { id: 'sip', label: 'SIP / HOMER & AVTEST' },
    { id: 'traces', label: 'Avaya Traces' }, { id: 'rtcpmon', label: 'Media Quality' }] },
  { id: 'events', label: 'Operations', icon: '🔍', subItems: [
    { id: 'incidents', label: 'Incidents & Investigations' }, { id: 'active', label: 'Alerts' }, { id: 'rules', label: 'Source Alert Policies' },
    { id: 'outbox', label: 'Notification Audit' }, { id: 'explorer', label: 'Logs & Events' }] },
  { id: 'cloud', label: 'Cloud & Dependencies', icon: '☁️', subItems: [
    { id: 'inventory', label: 'Cloud Resources' }] },
  { id: 'dashboards', label: 'Dashboards & Reports', icon: '📑', subItems: [
    { id: 'dashboards', label: 'Investigation Snapshots' }] },
  { id: 'management', label: 'Platform Management', icon: '⚙️', subItems: [
    { id: 'telemetry-health', label: 'Sources, Agents & Resilience' }] },
];

export const NavigationSidebar: React.FC<{ onNavigate: () => void }> = ({ onNavigate }) => {
  const { activeSection, activeSubSection, navigate } = useInvestigation();
  const [collapsed, setCollapsed] = useState(false);
  const openSection: typeof navigate = (...args) => {
    navigate(...args);
    onNavigate();
  };

  return (
    <aside id="main-navigation" className={`nav-sidebar ${collapsed ? 'collapsed' : ''}`} aria-label="Main Navigation">
      <div className="sidebar-header">
        <button className="brand-logo" onClick={() => openSection('overview')} aria-label="Nawari overview">
          <span className="logo-symbol">◆</span>
          {!collapsed && (
            <span className="logo-text">
              <strong>NAWARI</strong>
              <small>OBSERVABILITY</small>
            </span>
          )}
        </button>
        <button
          className="collapse-toggle"
          onClick={() => setCollapsed(!collapsed)}
          title={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
          aria-label="Toggle sidebar collapse"
        >
          {collapsed ? '→' : '←'}
        </button>
      </div>

      <nav className="sidebar-nav">
        {NAV_SECTIONS.map((section) => {
          const isActive = activeSection === section.id;
          return (
            <div key={section.id} className={`nav-group ${isActive ? 'active' : ''}`}>
              <button
                className={`nav-item ${isActive ? 'selected' : ''}`}
                onClick={() => {
                  const defaultSub = section.subItems && section.subItems.length > 0 ? section.subItems[0].id : null;
                  openSection(section.id, defaultSub);
                }}
                title={section.label}
                aria-current={isActive ? 'true' : undefined}
              >
                <span className="nav-icon">{section.icon}</span>
                {!collapsed && <span className="nav-label">{section.label}</span>}
                {!collapsed && section.badge && (
                  <span className={`nav-badge ${section.badgeType || 'info'}`}>{section.badge}</span>
                )}
              </button>

              {!collapsed && isActive && section.subItems && (
                <div className="nav-subitems">
                  {section.subItems.map((sub) => {
                    const isSubActive = activeSubSection === sub.id ||
                      (sub.id === 'sip' && ['homer', 'traces', 'avaya_traces', 'rtcp', 'rtcpmon'].includes(activeSubSection || ''));
                    return (
                      <button
                        key={sub.id}
                        className={`nav-subitem ${isSubActive ? 'selected' : ''}`}
                        aria-current={isSubActive ? 'page' : undefined}
                        onClick={() => openSection(section.id, sub.id)}
                      >
                        <span className="sub-indicator">·</span>
                        <span className="sub-label">{sub.label}</span>
                      </button>
                    );
                  })}
                </div>
              )}
            </div>
          );
        })}
      </nav>

      {!collapsed && (
        <div className="sidebar-footer">
          <div className="release-badge">
            <span>Core v0.1.0</span>
          </div>
        </div>
      )}
    </aside>
  );
};
