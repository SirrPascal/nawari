import React, { StrictMode, Suspense, lazy, useEffect, useRef, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { InvestigationProvider, useInvestigation } from './context/InvestigationContext';
import { NavigationSidebar } from './components/NavigationSidebar';
import { GlobalTopBar } from './components/GlobalTopBar';
import { AIAssistantDrawer } from './components/AIAssistantDrawer';

import './style.css';
import './metrics.css';
import './enterprise.css';

// Lazy loaded page components
const EnterpriseOverviewPage = lazy(() =>
  import('./pages/EnterpriseOverviewPage').then((m) => ({ default: m.EnterpriseOverviewPage }))
);
const DeviceInventoryPage = lazy(() =>
  import('./pages/DeviceInventoryPage').then((m) => ({ default: m.DeviceInventoryPage }))
);
const DeviceDetailPage = lazy(() =>
  import('./pages/DeviceDetailPage').then((m) => ({ default: m.DeviceDetailPage }))
);
const NetworkTopologyPage = lazy(() =>
  import('./pages/NetworkTopologyPage').then((m) => ({ default: m.NetworkTopologyPage }))
);
const PathVisualizationPage = lazy(() =>
  import('./pages/PathVisualizationPage').then((m) => ({ default: m.PathVisualizationPage }))
);
const EndpointInventoryPage = lazy(() =>
  import('./pages/EndpointInventoryPage').then((m) => ({ default: m.EndpointInventoryPage }))
);
const EndpointDetailPage = lazy(() =>
  import('./pages/EndpointDetailPage').then((m) => ({ default: m.EndpointDetailPage }))
);
const IncidentListPage = lazy(() =>
  import('./pages/IncidentListPage').then((m) => ({ default: m.IncidentListPage }))
);
const IncidentDetailPage = lazy(() =>
  import('./pages/IncidentDetailPage').then((m) => ({ default: m.IncidentDetailPage }))
);
const SyntheticServicePage = lazy(() =>
  import('./pages/SyntheticServicePage').then((m) => ({ default: m.SyntheticServicePage }))
);
const SyntheticTestsPage = lazy(() =>
  import('./pages/SyntheticTestsPage').then((m) => ({ default: m.SyntheticTestsPage }))
);
const TelemetryHealthPage = lazy(() =>
  import('./pages/TelemetryHealthPage').then((m) => ({ default: m.TelemetryHealthPage }))
);
const DigitalExperiencePage = lazy(() =>
  import('./pages/DigitalExperiencePage').then((m) => ({ default: m.DigitalExperiencePage }))
);
const GlobalMapPage = lazy(() =>
  import('./pages/GlobalMapPage').then((m) => ({ default: m.GlobalMapPage }))
);
const AlertsPage = lazy(() =>
  import('./pages/AlertsPage').then((m) => ({ default: m.AlertsPage }))
);
const WanInsightsPage = lazy(() =>
  import('./pages/WanInsightsPage').then((m) => ({ default: m.WanInsightsPage }))
);
const TrafficInsightsPage = lazy(() =>
  import('./pages/TrafficInsightsPage').then((m) => ({ default: m.TrafficInsightsPage }))
);
const EventExplorerPage = lazy(() => import('./pages/EventExplorerPage').then((m) => ({ default: m.EventExplorerPage })));
const AssurancePage = lazy(() => import('./pages/AssurancePage').then((m) => ({ default: m.AssurancePage })));
const CloudInsightsPage = lazy(() =>
  import('./pages/CloudInsightsPage').then((m) => ({ default: m.CloudInsightsPage }))
);
const DashboardsPage = lazy(() =>
  import('./pages/DashboardsPage').then((m) => ({ default: m.DashboardsPage }))
);
const NetworkDiscoveryPage = lazy(() =>
  import('./pages/NetworkDiscoveryPage').then((m) => ({ default: m.NetworkDiscoveryPage }))
);
const UnconfiguredModulePage = lazy(() =>
  import('./pages/UnconfiguredModulePage').then((m) => ({ default: m.UnconfiguredModulePage }))
);

const AppContent: React.FC = () => {
  const { activeSection, activeSubSection, selectedEntityId } = useInvestigation();

  const [navigationOpen, setNavigationOpen] = useState(false);
  const [theme, setTheme] = useState<'light' | 'dark'>(() => localStorage.getItem('nawari_theme') === 'dark' ? 'dark' : 'light');
  useEffect(() => { localStorage.setItem('nawari_theme', theme); }, [theme]);
  const menuRef = useRef<HTMLButtonElement>(null);
  const contentRef = useRef<HTMLElement>(null);
  useEffect(() => { contentRef.current?.scrollTo(0, 0); }, [activeSection, activeSubSection]);
  const closeNavigation = () => {
    setNavigationOpen(false);
    menuRef.current?.focus();
  };

  useEffect(() => {
    if (navigationOpen) {
      document.querySelector<HTMLButtonElement>('#main-navigation .nav-item[aria-current="true"]')?.focus();
    }
  }, [navigationOpen]);

  const renderActiveView = () => {
    switch (activeSection) {
      case 'overview':
        if (activeSubSection === 'assurance') return <AssurancePage view="services" />;
        if (activeSubSection === 'services') return <AssurancePage view="services" />;
        if (activeSubSection === 'map') {
          return <GlobalMapPage />;
        }
        return <EnterpriseOverviewPage />;

      case 'synthetics':
        if (!activeSubSection || activeSubSection === 'service-assurance') return <SyntheticServicePage />;
        if (activeSubSection === 'path') {
          return <PathVisualizationPage />;
        }
        if (activeSubSection === 'http' || activeSubSection === 'dns') {
          return <SyntheticServicePage key={activeSubSection} initialKind={activeSubSection} />;
        }
        if (['sip', 'homer', 'traces', 'avaya_traces', 'rtcp', 'rtcpmon'].includes(activeSubSection || '')) {
          return <AssurancePage view="voice" />;
        }
        return <SyntheticTestsPage />;

      case 'endpoints':
        if (activeSubSection === 'path') return <PathVisualizationPage />;
        if (activeSubSection === 'experience') return <DigitalExperiencePage />;
        if (selectedEntityId) {
          return <EndpointDetailPage endpointId={selectedEntityId} />;
        }
        return <EndpointInventoryPage />;

      case 'devices':
        if (activeSubSection === 'discovery') return <NetworkDiscoveryPage />;
        if (activeSubSection === 'wan') return <WanInsightsPage />;
        if (activeSubSection === 'traffic') return <TrafficInsightsPage />;
        if (activeSubSection === 'internet') return <UnconfiguredModulePage moduleKey="internet" />;
        if (selectedEntityId) {
          return <DeviceDetailPage deviceId={selectedEntityId} />;
        }
        if (activeSubSection === 'topology') {
          return <NetworkTopologyPage />;
        }
        return <DeviceInventoryPage />;

      case 'events':
        if (['active','rules','outbox'].includes(activeSubSection || '')) return <AlertsPage />;
        if (activeSubSection === 'explorer') return <EventExplorerPage />;
        if (selectedEntityId) {
          return <IncidentDetailPage incidentId={selectedEntityId} />;
        }
        return <IncidentListPage />;

      case 'alerts':
        return <AlertsPage />;

      case 'wan':
        return <WanInsightsPage />;

      case 'traffic':
        return <TrafficInsightsPage />;

      case 'communications':
        return <AssurancePage view={activeSubSection === 'teams' ? 'teams' : 'voice'} />;

      case 'cloud':
        if (activeSubSection === 'teams') return <AssurancePage view="teams" />;
        return <CloudInsightsPage />;

      case 'connected-devices':
        return <DeviceInventoryPage />;

      case 'dashboards':
        return <DashboardsPage />;

      case 'management':
        return <TelemetryHealthPage />;

      case 'internet':
        return <UnconfiguredModulePage moduleKey={activeSection} />;

      default:
        return <EnterpriseOverviewPage />;
    }
  };

  return (
    <div className="app-shell" data-theme={theme} data-navigation-open={navigationOpen} onKeyDown={(event) => {
      if (navigationOpen && event.key === 'Escape') closeNavigation();
    }}>
      <NavigationSidebar onNavigate={closeNavigation} />
      {navigationOpen && <button className="navigation-backdrop" aria-label="Close navigation" onClick={closeNavigation} />}
      <div className="app-main-container">
        <div className="mobile-navigation-bar">
          <button ref={menuRef} className="btn btn-secondary" aria-controls="main-navigation"
            aria-expanded={navigationOpen} onClick={() => setNavigationOpen(!navigationOpen)}>
            {navigationOpen ? 'Close menu' : 'Menu'}
          </button>
        </div>
        <GlobalTopBar showScopeSelectors={!['assurance', 'teams', 'explorer', 'sip', 'homer', 'traces', 'avaya_traces', 'rtcp', 'rtcpmon', 'http', 'dns', 'service-assurance', 'experience', 'map'].includes(activeSubSection || '') &&
          !(activeSection === 'synthetics' && !activeSubSection)}
          theme={theme} onToggleTheme={() => setTheme((current) => current === 'dark' ? 'light' : 'dark')} />
        <main className="app-content-body" ref={contentRef} id="main-content">
          <Suspense
            fallback={
              <div className="page-loading">
                <div className="spinner" />
                <p>Loading view…</p>
              </div>
            }
          >
            {renderActiveView()}
          </Suspense>
        </main>
        <AIAssistantDrawer />
      </div>
    </div>
  );
};

export function App() {
  return (
    <InvestigationProvider>
      <AppContent />
    </InvestigationProvider>
  );
}

const rootEl = document.getElementById('root');
if (rootEl) {
  createRoot(rootEl).render(
    <StrictMode>
      <App />
    </StrictMode>
  );
}
