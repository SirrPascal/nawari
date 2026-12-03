import React, { useState, useEffect, useRef } from 'react';
import { useInvestigation } from '../context/InvestigationContext';
import { SearchResults } from '../types';

export function GlobalTopBar({ theme, onToggleTheme, showScopeSelectors }: {
  theme: 'light' | 'dark'; onToggleTheme: () => void; showScopeSelectors: boolean;
}) {
  const {
    tenant,
    setTenant,
    site,
    setSite,
    token,
    setToken,
    aiDrawerOpen,
    setAiDrawerOpen,
    triggerAiInvestigation,
    navigate,
    authHeader,
  } = useInvestigation();

  const [authContext, setAuthContext] = useState<{ authorization?: string; role?: string }>();
  const authorization = authHeader.Authorization;
  useEffect(() => {
    const controller = new AbortController();
    fetch('/api/v1/auth/context', { headers: authorization ? { Authorization: authorization } : {}, signal: controller.signal })
      .then(response => response.ok ? response.json() : null)
      .then(value => { if (!controller.signal.aborted) setAuthContext({ authorization, role: value?.role }); })
      .catch(() => { if (!controller.signal.aborted) setAuthContext({ authorization }); });
    return () => controller.abort();
  }, [authorization]);
  const authenticatedRole = authContext?.authorization === authorization ? authContext?.role : undefined;

  const [searchQuery, setSearchQuery] = useState('');
  const [searchResults, setSearchResults] = useState<SearchResults | null>(null);
  const [searchOpen, setSearchOpen] = useState(false);
  const [authModalOpen, setAuthModalOpen] = useState(false);
  const [tokenDraft, setTokenDraft] = useState(token);
  const [mode, setMode] = useState<string>();
  const searchInputRef = useRef<HTMLInputElement>(null);
  const searchRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const controller = new AbortController();
    fetch('/healthz', { signal: controller.signal })
      .then((response) => response.ok ? response.json() : null)
      .then((health) => setMode(health?.mode))
      .catch(() => {});
    return () => controller.abort();
  }, []);

  // Live search debounced
  useEffect(() => {
    if (!searchQuery.trim() || searchQuery.trim().length < 2) {
      setSearchResults(null);
      return;
    }
    const controller = new AbortController();
    setSearchResults(null);
    const timer = setTimeout(() => {
      fetch(`/api/v1/search?q=${encodeURIComponent(searchQuery.trim())}`, {
        headers: authHeader,
        signal: controller.signal,
      })
        .then((res) => (res.ok ? res.json() : null))
        .then((data: SearchResults | null) => {
          if (data) setSearchResults(data);
        })
        .catch(() => {});
    }, 250);

    return () => { clearTimeout(timer); controller.abort(); };
  }, [searchQuery, authHeader]);

  // Click outside search closes dropdown
  useEffect(() => {
    const handleClickOutside = (e: MouseEvent) => {
      if (searchRef.current && !searchRef.current.contains(e.target as Node)) {
        setSearchOpen(false);
      }
    };
    document.addEventListener('mousedown', handleClickOutside);
    return () => document.removeEventListener('mousedown', handleClickOutside);
  }, []);

  return (
    <header className="global-topbar">
      <div className="topbar-left">
        <button className="btn btn-secondary" onClick={onToggleTheme} aria-label="Dark theme" aria-pressed={theme === 'dark'}>
          {theme === 'dark' ? 'Dark' : 'Light'}
        </button>
        <span className="status-badge environment-badge" role="status">
          {mode === 'fixture' ? 'Fixture environment' : mode === 'authenticated' ? 'Authenticated environment' : 'Environment unknown'}
        </span>
        {showScopeSelectors && <>
        {/* Tenant Selector */}
        <div className="selector-group">
          <label htmlFor="tenant-select" className="selector-label">Tenant</label>
          <select
            id="tenant-select"
            className="topbar-select"
            value={tenant}
            onChange={(e) => setTenant(e.target.value)}
          >
            <option value="default">Default tenant</option>
            <option value="tenant-incident-test">Staging / Lab</option>
            <option value="fixture">Controlled Fixture</option>
          </select>
        </div>

        {/* Site Selector */}
        <div className="selector-group">
          <label htmlFor="site-select" className="selector-label">Site</label>
          <select
            id="site-select"
            className="topbar-select"
            value={site}
            onChange={(e) => setSite(e.target.value)}
          >
            <option value="all">All Sites (Global)</option>
            <option value="dc1">DC1 · Primary Datacenter</option>
            <option value="branch-01">Branch-01 · Regional</option>
            <option value="remote">Remote Workers</option>
          </select>
        </div>

        </>}

        {/* Global Search Bar */}
        <div className="search-container" ref={searchRef} onKeyDown={(event) => {
          if (event.key === 'Escape') {
            setSearchOpen(false);
            searchInputRef.current?.focus();
          }
          if (event.key === 'ArrowDown' && event.target === searchInputRef.current) {
            const firstResult = searchRef.current?.querySelector<HTMLButtonElement>('.search-item');
            if (firstResult) {
              event.preventDefault();
              firstResult.focus();
            }
          }
        }}>
          <input
            type="search"
            ref={searchInputRef}
            aria-label="Search Nawari"
            aria-controls={searchOpen && searchResults ? "global-search-results" : undefined}
            className="global-search-input"
            placeholder="Search endpoints, devices, incidents, IPs…"
            value={searchQuery}
            onChange={(e) => {
              setSearchQuery(e.target.value);
              setSearchOpen(true);
            }}
            onFocus={() => setSearchOpen(true)}
          />
          {searchOpen && searchResults && (
            <div id="global-search-results" className="search-dropdown">
              {searchResults.devices.length > 0 && (
                <div className="search-section">
                  <div className="search-section-title">Devices ({searchResults.devices.length})</div>
                  {searchResults.devices.map((d) => (
                    <button type="button"
                      key={d.device_id}
                      className="search-item"
                      onClick={() => {
                        navigate('devices', 'inventory', d.device_id);
                        setSearchOpen(false);
                      }}
                    >
                      <span className="item-icon">🖧</span>
                      <span className="item-details">
                        <strong>{d.name}</strong>
                        <small>{d.device_role} · {d.management_ip || 'No IP'} · {d.health_status}</small>
                      </span>
                    </button>
                  ))}
                </div>
              )}

              {searchResults.endpoints.length > 0 && (
                <div className="search-section">
                  <div className="search-section-title">Endpoints ({searchResults.endpoints.length})</div>
                  {searchResults.endpoints.map((ep) => (
                    <button type="button"
                      key={ep.endpoint_id}
                      className="search-item"
                      onClick={() => {
                        navigate('endpoints', 'inventory', ep.endpoint_id);
                        setSearchOpen(false);
                      }}
                    >
                      <span className="item-icon">💻</span>
                      <span className="item-details">
                        <strong>{ep.primary_hostname || ep.display_name}</strong>
                        <small>{ep.os_family} · {ep.site_id}</small>
                      </span>
                    </button>
                  ))}
                </div>
              )}

              {searchResults.incidents.length > 0 && (
                <div className="search-section">
                  <div className="search-section-title">Incidents ({searchResults.incidents.length})</div>
                  {searchResults.incidents.map((inc) => (
                    <button type="button"
                      key={inc.incident_id}
                      className="search-item"
                      onClick={() => {
                        navigate('events', 'incidents', inc.incident_id);
                        setSearchOpen(false);
                      }}
                    >
                      <span className="item-icon">⚠️</span>
                      <span className="item-details">
                        <strong>{inc.title}</strong>
                        <small>Sev {inc.severity} · {inc.suspected_domain} · {inc.state}</small>
                      </span>
                    </button>
                  ))}
                </div>
              )}

              {searchResults.devices.length === 0 &&
                searchResults.endpoints.length === 0 &&
                searchResults.incidents.length === 0 && (
                  <div className="search-no-results">No entities matched "{searchQuery}"</div>
                )}
            </div>
          )}
        </div>
      </div>

      <div className="topbar-right">
        <span className="muted" title="Each view states its source freshness and analysis window">Source time windows</span>

        {/* AI Assistant Toggle Button */}
        <button
          className={`ai-assistant-toggle ${aiDrawerOpen ? 'active' : ''}`}
          onClick={() => {
            if (!aiDrawerOpen) {
              triggerAiInvestigation({ id: 'active-environment', type: 'device' });
            } else {
              setAiDrawerOpen(false);
            }
          }}
          title="Toggle AI Diagnostic Assistant"
        >
          <span className="ai-spark">✨</span>
          <span>AI Diagnostics</span>
        </button>

        {/* Alerts Notification Bell */}
        <button
          className="notification-bell"
          onClick={() => navigate('events', 'incidents')}
          title="View active incidents and alerts"
        >
          <span>🔔</span>
        </button>

        {/* Auth / Operator Profile */}
        <button
          className="operator-profile-btn"
          onClick={() => setAuthModalOpen(true)}
          title={authenticatedRole ? `Authenticated ${authenticatedRole}` : 'Authentication required'}
        >
          <span className={`status-indicator ${authenticatedRole ? 'online' : 'unauth'}`} />
          <span>{authenticatedRole ? authenticatedRole[0].toUpperCase() + authenticatedRole.slice(1) : 'Sign in'}</span>
        </button>
      </div>

      {/* Auth Token Dialog */}
      {authModalOpen && (
        <div className="modal-backdrop" onClick={() => setAuthModalOpen(false)}>
          <div className="modal-dialog" onClick={(e) => e.stopPropagation()}>
            <h3>Operator Token Settings</h3>
            <p className="modal-desc">
              Provide a scoped operator bearer token to access privileged topology reconciliation, enrollment bootstrap, and unredacted serial identifiers.
            </p>
            <div className="form-group">
              <label htmlFor="token-input">Bearer Token</label>
              <input
                id="token-input"
                type="password"
                className="text-input"
                placeholder="nawari_api_..."
                value={tokenDraft}
                onChange={(e) => setTokenDraft(e.target.value)}
              />
            </div>
            <div className="modal-actions">
              <button
                className="btn btn-secondary"
                onClick={() => {
                  setTokenDraft('');
                  setToken('');
                  setAuthModalOpen(false);
                }}
              >
                Clear Token
              </button>
              <button
                className="btn btn-primary"
                onClick={() => {
                  setToken(tokenDraft);
                  setAuthModalOpen(false);
                }}
              >
                Save
              </button>
            </div>
          </div>
        </div>
      )}
    </header>
  );
};
