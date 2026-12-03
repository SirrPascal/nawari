import React, { createContext, useContext, useState, useEffect, useCallback, useMemo, ReactNode } from 'react';

export type TimeRangePreset = '15m' | '1h' | '6h' | '24h' | '7d' | '30d' | 'custom';

export interface InvestigationContextValue {
  tenant: string;
  setTenant: (tenant: string) => void;
  site: string;
  setSite: (site: string) => void;
  timePreset: TimeRangePreset;
  setTimePreset: (preset: TimeRangePreset) => void;
  customStart: number | null;
  customEnd: number | null;
  setCustomTimeRange: (start: number, end: number) => void;
  token: string;
  setToken: (token: string) => void;
  activeSection: string;
  setActiveSection: (section: string) => void;
  activeSubSection: string | null;
  setActiveSubSection: (sub: string | null) => void;
  selectedEntityId: string | null;
  setSelectedEntityId: (id: string | null) => void;
  aiDrawerOpen: boolean;
  setAiDrawerOpen: (open: boolean) => void;
  aiTarget: { id: string; type: 'incident' | 'device' | 'endpoint' } | null;
  triggerAiInvestigation: (target: { id: string; type: 'incident' | 'device' | 'endpoint' }) => void;
  authHeader: Record<string, string>;
  navigate: (section: string, subSection?: string | null, entityId?: string | null) => void;
}

const InvestigationContext = createContext<InvestigationContextValue | null>(null);

export const InvestigationProvider: React.FC<{ children: ReactNode }> = ({ children }) => {
  // Read initial values from URL query parameters
  const getParam = (k: string) => new URLSearchParams(window.location.search).get(k);

  const [tenant, setTenantState] = useState<string>(() => getParam('tenant') || 'default');
  const [site, setSiteState] = useState<string>(() => getParam('site') || 'all');
  const [timePreset, setTimePresetState] = useState<TimeRangePreset>(() => (getParam('range') as TimeRangePreset) || '1h');
  const [customStart, setCustomStart] = useState<number | null>(() => {
    const s = getParam('start');
    return s ? Number(s) : null;
  });
  const [customEnd, setCustomEnd] = useState<number | null>(() => {
    const e = getParam('end');
    return e ? Number(e) : null;
  });

  const [token, setToken] = useState<string>(() => localStorage.getItem('nawari_token') || '');
  const [activeSection, setActiveSectionState] = useState<string>(() => getParam('section') || 'overview');
  const [activeSubSection, setActiveSubSectionState] = useState<string | null>(() => getParam('sub') || null);
  const [selectedEntityId, setSelectedEntityIdState] = useState<string | null>(() => getParam('id') || null);

  const [aiDrawerOpen, setAiDrawerOpen] = useState(false);
  const [aiTarget, setAiTarget] = useState<{ id: string; type: 'incident' | 'device' | 'endpoint' } | null>(null);

  useEffect(() => {
    const restore = () => {
      const params = new URLSearchParams(window.location.search);
      setActiveSectionState(params.get('section') || 'overview');
      setActiveSubSectionState(params.get('sub'));
      setSelectedEntityIdState(params.get('id'));
      setTenantState(params.get('tenant') || 'default');
      setSiteState(params.get('site') || 'all');
      setTimePresetState((params.get('range') || '1h') as TimeRangePreset);
      setCustomStart(params.has('start') ? Number(params.get('start')) : null);
      setCustomEnd(params.has('end') ? Number(params.get('end')) : null);
    };
    window.addEventListener('popstate', restore);
    return () => window.removeEventListener('popstate', restore);
  }, []);

  // Sync state to URL and localStorage
  const syncUrl = useCallback((updates: Record<string, string | null>) => {
    const params = new URLSearchParams(window.location.search);
    Object.entries(updates).forEach(([key, val]) => {
      if (val === null || val === undefined || val === '') {
        params.delete(key);
      } else {
        params.set(key, val);
      }
    });
    const search = params.toString();
    if (search !== window.location.search.slice(1)) window.history.pushState(null, '', search ? '?' + search : window.location.pathname);
  }, []);

  const setTenant = (newTenant: string) => {
    setTenantState(newTenant);
    syncUrl({ tenant: newTenant });
  };

  const setSite = (newSite: string) => {
    setSiteState(newSite);
    syncUrl({ site: newSite === 'all' ? null : newSite });
  };

  const setTimePreset = (preset: TimeRangePreset) => {
    setTimePresetState(preset);
    if (preset !== 'custom') {
      setCustomStart(null);
      setCustomEnd(null);
      syncUrl({ range: preset, start: null, end: null });
    } else {
      syncUrl({ range: 'custom' });
    }
  };

  const setCustomTimeRange = (start: number, end: number) => {
    setTimePresetState('custom');
    setCustomStart(start);
    setCustomEnd(end);
    syncUrl({ range: 'custom', start: String(start), end: String(end) });
  };

  const setActiveSection = (section: string) => {
    setActiveSectionState(section);
    setActiveSubSectionState(null);
    setSelectedEntityIdState(null);
    syncUrl({ section, sub: null, id: null });
  };

  const setActiveSubSection = (sub: string | null) => {
    setActiveSubSectionState(sub);
    syncUrl({ sub });
  };

  const setSelectedEntityId = (id: string | null) => {
    setSelectedEntityIdState(id);
    syncUrl({ id });
  };

  const navigate = (section: string, subSection?: string | null, entityId?: string | null) => {
    setActiveSectionState(section);
    setActiveSubSectionState(subSection || null);
    setSelectedEntityIdState(entityId || null);
    syncUrl({
      section,
      sub: subSection || null,
      id: entityId || null,
      call_id: null,
      trace_id: null,
    });
  };

  const triggerAiInvestigation = (target: { id: string; type: 'incident' | 'device' | 'endpoint' }) => {
    setAiTarget(target);
    setAiDrawerOpen(true);
  };

  useEffect(() => {
    if (token) {
      localStorage.setItem('nawari_token', token);
    } else {
      localStorage.removeItem('nawari_token');
    }
  }, [token]);

  const authHeader = useMemo(() => {
    const headers: Record<string, string> = {};
    if (token) headers.Authorization = 'Bearer ' + token;
    return headers;
  }, [token]);

  return (
    <InvestigationContext.Provider
      value={{
        tenant,
        setTenant,
        site,
        setSite,
        timePreset,
        setTimePreset,
        customStart,
        customEnd,
        setCustomTimeRange,
        token,
        setToken,
        activeSection,
        setActiveSection,
        activeSubSection,
        setActiveSubSection,
        selectedEntityId,
        setSelectedEntityId,
        aiDrawerOpen,
        setAiDrawerOpen,
        aiTarget,
        triggerAiInvestigation,
        authHeader,
        navigate,
      }}
    >
      {children}
    </InvestigationContext.Provider>
  );
};

export const useInvestigation = (): InvestigationContextValue => {
  const ctx = useContext(InvestigationContext);
  if (!ctx) {
    throw new Error('useInvestigation must be used within an InvestigationProvider');
  }
  return ctx;
};
