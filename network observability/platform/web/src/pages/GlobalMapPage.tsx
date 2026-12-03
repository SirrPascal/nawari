import { useEffect, useMemo, useRef, useState } from 'react';
import { FullscreenControl, LngLatBounds, Map as MapLibreMap, NavigationControl, Popup, setWorkerUrl } from 'maplibre-gl';
import type { GeoJSONSource, StyleSpecification } from 'maplibre-gl';
import worker from 'maplibre-gl/dist/maplibre-gl-worker.mjs?url';
import 'maplibre-gl/dist/maplibre-gl.css';
import { useInvestigation } from '../context/InvestigationContext';

setWorkerUrl(worker);

type Coordinates = [number, number];
type Status = 'healthy' | 'degraded' | 'critical' | 'unavailable' | 'unknown' | 'stale';
type Site = {
  site_id: string; name: string; country_code: string; region: string; city: string;
  environment: string | null; site_type: string | null; coordinates: Coordinates | null;
  precision: string | null; provenance: string | null; approved_at: number | null;
  status: Status; last_observed_at: number | null; endpoint_count: number;
  service_counts: Record<Status, number>;
  devices: { device_id: string; name: string; device_role: string; source: string | null;
             observed_at: number | null; status: Status }[];
  checks: { test_id: string; service_id: string; name: string; category: string; location_id: string;
            kind: string; status: Status; observed_at: number | null; resolved_ip?: string; metrics: Record<string, number> }[];
  incidents: { incident_id: string; title: string; severity: number; updated_at: number }[];
};
type Link = { link_id: string; site_a_id: string; site_b_id: string; kind: string; provenance: string; observation_at: number | null };
type MapData = { sites: Site[]; links: Link[]; tiles: { template: string; attribution: string } | null; mode: string; can_configure: boolean };
const colors: Record<Status, string> = {
  healthy: '#159367', degraded: '#b5680c', critical: '#d52942', unavailable: '#9f194d', unknown: '#64748b', stale: '#7355ac',
};
const time = (value: number | null) => value == null ? 'No observation' : new Date(value * 1000).toLocaleString();
function checkStatus(checks: Site['checks']): Status {
  const statuses = new Set(checks.filter((check) => check.kind !== 'icmp').map((check) => check.status));
  if (statuses.has('degraded')) return 'degraded';
  if (statuses.has('unavailable')) return statuses.has('healthy') ? 'degraded' : 'unavailable';
  if (statuses.has('healthy')) return 'healthy';
  return statuses.has('stale') ? 'stale' : 'unknown';
}
const title = (str: string) => str.replaceAll('_', ' ').replace(/^./, (value) => value.toUpperCase());

function makeStyle(tiles: MapData['tiles'], dark: boolean): StyleSpecification {
  const style: StyleSpecification = {
    version: 8,
    sources: {
      countries: { type: 'geojson', data: '/geography/countries.geojson', attribution: 'Made with Natural Earth' },
      cities: { type: 'geojson', data: '/geography/cities.geojson' },
    },
    layers: [
      { id: 'water', type: 'background', paint: { 'background-color': dark ? '#111f31' : '#d9e8f3' } },
      { id: 'countries', type: 'fill', source: 'countries', paint: { 'fill-color': dark ? '#283847' : '#eef0e6', 'fill-outline-color': dark ? '#667485' : '#9aa7ae' } },
      { id: 'city-labels', type: 'symbol', source: 'cities', minzoom: 3.5, layout: {
        'text-field': ['get', 'name'], 'text-font': ['sans-serif'], 'text-size': 11, 'text-offset': [0, .65],
        'text-anchor': 'top', 'symbol-spacing': 120,
      }, paint: { 'text-color': dark ? '#d6e2ef' : '#34495f', 'text-halo-color': dark ? '#1c2937' : '#f4f4ec', 'text-halo-width': 1 } },
      { id: 'cities', type: 'circle', source: 'cities', minzoom: 2, paint: {
        'circle-color': dark ? '#b0c2cf' : '#556d7a', 'circle-radius': 2.5, 'circle-opacity': .72,
      } },
    ],
  };
  if (tiles) {
    style.sources.basemap = { type: 'raster', tiles: [window.location.origin + tiles.template], tileSize: 256, attribution: tiles.attribution };
    style.layers.push({ id: 'approved-basemap', type: 'raster', source: 'basemap',
      paint: { 'raster-brightness-max': dark ? .7 : 1, 'raster-saturation': dark ? -.5 : 0 } });
  }
  return style;
}

function SpatialMap({ sites, links, tiles, dark, select }: {
  sites: Site[]; links: Link[]; tiles: MapData['tiles']; dark: boolean; select: (site: string) => void;
}) {
  const element = useRef<HTMLDivElement>(null);
  const map = useRef<MapLibreMap | null>(null);
  const [ready, setReady] = useState(false);
  const [problem, setProblem] = useState('');
  const lastFit = useRef('');
  const onSelect = useRef(select);
  useEffect(() => { onSelect.current = select; }, [select]);
  const tilePath = tiles?.template, attribution = tiles?.attribution;
  useEffect(() => {
    if (!element.current) return;
    lastFit.current = '';
    setProblem('');
    const selectedTiles = tilePath && attribution ? { template: tilePath, attribution } : null;
    let view: MapLibreMap;
    try {
      view = new MapLibreMap({ container: element.current, style: makeStyle(selectedTiles, dark), center: [18, 13], zoom: 0.9,
        maxZoom: 17, renderWorldCopies: false, dragRotate: false, cooperativeGestures: true, maxPitch: 0 });
    } catch {
      setProblem('The map renderer is unavailable. Site evidence is available below.');
      return;
    }
    map.current = view;
    view.addControl(new NavigationControl({ showCompass: false }), 'top-right');
    view.addControl(new FullscreenControl(), 'top-right');
    view.on('error', () => setProblem(selectedTiles ? 'A map resource failed to load. The local basemap remains available.' : 'Some geographic resources did not load.'));
    view.on('load', () => {
      const data = { type: 'FeatureCollection' as const, features: [] };
      view.addSource('site-links', { type: 'geojson', data });
      view.addLayer({ id: 'site-links', type: 'line', source: 'site-links', paint: {
        'line-color': dark ? '#abbbff' : '#3d50a2', 'line-width': 2, 'line-dasharray': [2, 2],
      } });
      view.addSource('monitored-sites', { type: 'geojson', data, cluster: true, clusterRadius: 36, clusterMaxZoom: 11 });
      view.addLayer({ id: 'site-clusters', type: 'circle', source: 'monitored-sites', filter: ['has', 'point_count'],
        paint: { 'circle-color': '#4456a5', 'circle-radius': ['step', ['get', 'point_count'], 13, 15, 17, 50, 21],
          'circle-stroke-width': 2, 'circle-stroke-color': '#fff' } });
      view.addLayer({ id: 'cluster-counts', type: 'symbol', source: 'monitored-sites', filter: ['has', 'point_count'],
        layout: { 'text-field': ['get', 'point_count_abbreviated'], 'text-font': ['sans-serif'], 'text-size': 12,
          'text-allow-overlap': true },
        paint: { 'text-color': '#fff' } });
      view.addLayer({ id: 'site-markers', type: 'circle', source: 'monitored-sites', filter: ['!', ['has', 'point_count']],
        paint: { 'circle-color': ['get', 'color'], 'circle-radius': 8, 'circle-stroke-width': 2, 'circle-stroke-color': '#fff' } });
      view.addLayer({ id: 'site-labels', type: 'symbol', source: 'monitored-sites', filter: ['!', ['has', 'point_count']],
        layout: { 'text-field': ['get', 'city'], 'text-font': ['sans-serif'], 'text-anchor': 'top', 'text-offset': [0, .9], 'text-size': 13 },
        paint: { 'text-color': dark ? '#edf4ff' : '#182e46', 'text-halo-color': dark ? '#152439' : '#f5f7f1', 'text-halo-width': 1.4 } });
      view.on('click', 'site-markers', (event) => {
        const id = event.features?.[0]?.properties.site_id;
        if (typeof id === 'string') onSelect.current(id);
      });
      view.on('click', 'site-clusters', async (event) => {
        const feature = event.features?.[0];
        if (!feature || feature.geometry.type !== 'Point') return;
        const id = feature.properties.cluster_id;
        const zoom = await (view.getSource('monitored-sites') as GeoJSONSource).getClusterExpansionZoom(id);
        view.easeTo({ center: feature.geometry.coordinates as Coordinates, zoom });
      });
      view.on('click', 'cities', (event) => {
        const feature = event.features?.[0];
        if (feature?.geometry.type === 'Point' && feature.properties.name) {
          new Popup().setLngLat(feature.geometry.coordinates as Coordinates).setText(String(feature.properties.name)).addTo(view);
        }
      });
      for (const layer of ['site-markers', 'site-clusters', 'cities']) {
        view.on('mouseenter', layer, () => { view.getCanvas().style.cursor = 'pointer'; });
        view.on('mouseleave', layer, () => { view.getCanvas().style.cursor = ''; });
      }
      setReady(true);
    });
    const observer = new ResizeObserver(() => view.resize());
    observer.observe(element.current);
    return () => { observer.disconnect(); map.current = null; view.remove(); setReady(false); };
  }, [dark, tilePath, attribution]);
  useEffect(() => {
    if (!ready || !map.current) return;
    const view = map.current;
    const approved = sites.flatMap((site) => site.coordinates ? [{ ...site, coordinates: site.coordinates }] : []);
    const byId = Object.fromEntries(approved.map((site) => [site.site_id, site.coordinates]));
    const points = view.getSource('monitored-sites') as GeoJSONSource | undefined;
    const lines = view.getSource('site-links') as GeoJSONSource | undefined;
    if (!points || !lines) return;
    points.setData({ type: 'FeatureCollection', features: approved.map((site) => ({
      type: 'Feature', geometry: { type: 'Point', coordinates: site.coordinates },
      properties: { site_id: site.site_id, city: site.city || site.name, color: colors[site.status] },
    })) });
    lines.setData({ type: 'FeatureCollection', features: links.flatMap((link) =>
      byId[link.site_a_id] && byId[link.site_b_id] ? [{ type: 'Feature' as const,
        geometry: { type: 'LineString' as const, coordinates: [byId[link.site_a_id], byId[link.site_b_id]] },
        properties: { provenance: link.provenance, kind: link.kind },
      }] : [],
    ) });
    const footprint = JSON.stringify(approved.map(({ site_id, coordinates }) => [site_id, coordinates]));
    if (lastFit.current === footprint) return;
    lastFit.current = footprint;
    if (approved.length) {
      const bounds = new LngLatBounds();
      approved.forEach((site) => bounds.extend(site.coordinates));
      view.fitBounds(bounds, { maxZoom: 9, padding: 52, duration: 0 });
    } else {
      view.jumpTo({ center: [18, 13], zoom: .9 });
    }
  }, [ready, sites, links]);
  return <>
    <div className="world-map" ref={element} aria-label="Geographic basemap of approved monitoring sites" />
    {problem && <p role="status" className="muted">{problem}</p>}
  </>;
}

const cases = ['region', 'country_code', 'site_id', 'environment', 'category', 'service_id', 'status', 'severity', 'source'] as const;
type Filter = typeof cases[number];
const labels: Record<Filter, string> = {
  region: 'Region', country_code: 'Country', site_id: 'Site', environment: 'Environment', category: 'Service category',
  service_id: 'Application', status: 'Status', severity: 'Incident severity', source: 'Monitoring source',
};

export function GlobalMapPage() {
  const { navigate, authHeader, selectedEntityId } = useInvestigation();
  const auth = authHeader.Authorization;
  const [dark, setDark] = useState(false);
  const [overlay, setOverlay] = useState(false);
  const [filtersOpen, setFiltersOpen] = useState(false);
  const [revision, setRevision] = useState(0);
  const [windowHours, setWindowHours] = useState(24);
  const [filter, setFilter] = useState<Partial<Record<Filter, string>>>(() =>
    selectedEntityId?.startsWith('service:') ? { service_id: selectedEntityId.slice(8) } : {});
  const [result, setResult] = useState<{ key: string; data?: MapData; error?: string }>();
  const key = JSON.stringify([auth, windowHours]);
  const active = result?.key === key ? result : undefined;
  const data = active?.data;

  useEffect(() => {
    const controller = new AbortController();
    fetch(`/api/v1/geography?window=${windowHours * 3600}`, {
      headers: auth ? { Authorization: auth } : undefined, signal: controller.signal,
    }).then((response) => {
      if (!response.ok) throw new Error(response.status === 401 ? 'Sign in to view site inventory.' : 'Site inventory is unavailable.');
      return response.json() as Promise<MapData>;
    }).then((value) => {
      if (!controller.signal.aborted) setResult({ key, data: value });
    }).catch((error: Error) => {
      if (!controller.signal.aborted) setResult({ key, error: error.message });
    });
    return () => controller.abort();
  }, [auth, key, revision, windowHours]);

  useEffect(() => {
    const timer = window.setInterval(() => setRevision((value) => value + 1), 60_000);
    return () => window.clearInterval(timer);
  }, []);

  const visible = useMemo(() => (data?.sites || []).map((site) => {
    if (!filter.service_id && !filter.category) return site;
    const checks = site.checks.filter((check) => (!filter.service_id || check.service_id === filter.service_id)
      && (!filter.category || check.category === filter.category));
    return { ...site, checks, status: checkStatus(checks) };
  }).filter((site) =>
    cases.every((field) => {
      const value = filter[field];
      if (!value) return true;
      if (field === 'severity') return site.incidents.some((item) => String(item.severity) === value);
      if (field === 'source') {
        if (value === 'Synthetic checks') return site.checks.length > 0;
        if (value === 'Zabbix') return site.devices.some((device) => device.source === 'Zabbix');
        if (value === 'Incidents') return site.incidents.length > 0;
        return site.devices.length > 0;
      }
      if (field === 'category' || field === 'service_id') return site.checks.some((item) => item[field] === value && item.observed_at != null);
      return site[field] === value;
    }),
  ), [data, filter]);
  const selected = visible.find((site) => site.site_id === selectedEntityId);
  const links = useMemo(() => overlay ? data?.links || [] : [], [data, overlay]);
  const select = (id: string) => navigate('overview', 'map', id);
  const unmapped = useMemo(() => visible.filter((site) => !site.coordinates), [visible]);
  const mapped = useMemo(() => visible.filter((site) => site.coordinates), [visible]);
  const choices = (field: Filter): [string, string][] => {
    if (!data) return [];
    const entries = data.sites.flatMap((site) => {
      if (field === 'site_id') return [[site.site_id, site.name]];
      if (field === 'service_id') return site.checks.map((check) => [check.service_id, check.name]);
      if (field === 'category') return site.checks.map((check) => [check.category, check.category]);
      if (field === 'severity') return site.incidents.map((item) => [String(item.severity), `Severity ${item.severity}`]);
      if (field === 'source') return ['Synthetic checks', 'Device inventory', 'Zabbix', 'Incidents'].map((source) => [source, source]);
      if (field === 'status') return Object.keys(colors).map((status) => [status, title(status)]);
      return site[field] ? [[site[field], site[field]]] : [];
    }) as [string, string][];
    return [...new Map(entries)].sort((a, b) => a[1].localeCompare(b[1]));
  };

  return <div className="page-container">
    <header className="page-header assurance-heading">
      <h1>Global Service Map</h1>
      <p className="page-subtitle">Approved site locations and observed service coverage</p>
    </header>
    {active?.error && <p role="alert">{active.error}</p>}
    {!active && <p role="status">Loading monitoring sites…</p>}
    <div className="world-map-layout">
    <section className="panel">
      <div className="world-map-toolbar">
        <button className="btn btn-secondary world-map-filter-toggle" aria-controls="world-map-filters"
          aria-expanded={filtersOpen} onClick={() => setFiltersOpen(!filtersOpen)}>Filters</button>
        <button className="btn btn-secondary" aria-pressed={dark} onClick={() => setDark(!dark)}>Dark map</button>
      </div>
      <div id="world-map-filters" className={`assurance-filters world-map-controls ${filtersOpen ? 'is-open' : ''}`}>
        {cases.map((field) => <label key={field}>{labels[field]} <select value={filter[field] || ''}
          onChange={(event) => setFilter({ ...filter, [field]: event.target.value })}>
          <option value="">All</option>
          {choices(field).map(([value, name]) => <option key={value} value={value}>{name}</option>)}
        </select></label>)}
        <label>Evidence window <select value={windowHours} onChange={(event) => setWindowHours(Number(event.target.value))}>
          <option value={1}>1 hour</option><option value={24}>24 hours</option><option value={168}>7 days</option>
        </select></label>
        <label><input type="checkbox" checked={overlay} onChange={(event) => setOverlay(event.target.checked)} /> Verified links</label>
      </div>
      {active && <SpatialMap sites={mapped} links={links} tiles={data?.tiles || null} dark={dark} select={select}/>}
      {data && !mapped.length && <p role="status">{data.sites.some((site) => site.coordinates)
        ? 'No mapped sites match the current filters.' : 'No geolocated monitoring sites configured.'}</p>}
      <ul className="world-map-legend" aria-label="Site status legend">
        {(Object.keys(colors) as Status[]).map((status) => <li key={status}><i style={{ backgroundColor: colors[status] }} />{title(status)}</li>)}
      </ul>
      {overlay && <ul>{links.filter((link) => mapped.some((s) => s.site_id === link.site_a_id)
        && mapped.some((s) => s.site_id === link.site_b_id)).map((link) =>
        <li key={link.link_id}>{link.site_a_id} ↔ {link.site_b_id} · {title(link.kind)} · {link.provenance}</li>)}</ul>}
    </section>
    <div className="world-map-panels">
      <section className="panel"><h2>Monitoring sites</h2>
        {mapped.length > 0 && <SiteList sites={mapped} select={select} selected={selectedEntityId} />}
        <h3>Unmapped sites</h3>
        {unmapped.length ? <SiteList sites={unmapped} select={select} selected={selectedEntityId} /> : <p>No unmapped sites in this view.</p>}
        {data?.can_configure && <SiteApproval key={selectedEntityId || 'new'} site={selected}
          authorization={auth} fixture={data.mode === 'fixture'} onSaved={() => window.location.reload()} />}
      </section>
      <section className="panel world-map-details">
        {selected ? <>
          <h2>{selected.name}</h2>
          <p>{selected.city}, {selected.country_code} · {selected.region} · {title(selected.site_type || 'unclassified')}</p>
          <p>{title(selected.status)} · {time(selected.last_observed_at)}</p>
          <p>{selected.precision ? `${title(selected.precision)} precision · ${selected.provenance}` : 'An approved location is unavailable.'}</p>
          <p>{selected.devices.length} devices · {selected.endpoint_count} endpoints</p>
          <ul className="world-map-legend" aria-label="Service coverage counts">
            {Object.entries(selected.service_counts).map(([state, count]) => <li key={state}>{title(state)} {count}</li>)}
          </ul>
          <h3>Measured checks</h3>
          {selected.checks.length ? <ul>{selected.checks.map((check) =>
            <li key={check.test_id}><button className="link-button" onClick={() => navigate('synthetics', 'service-assurance', check.test_id)}>{check.name} · {check.kind.toUpperCase()}</button>
              <small className="synthetic-measures">{title(check.status)} · {check.location_id} · {time(check.observed_at)}{check.resolved_ip && ' · ' + check.resolved_ip}</small>
              <small className="synthetic-measures">{Object.entries(check.metrics).map(([metric, value]) =>
                `${({icmp_rtt_ms: 'ICMP echo RTT', icmp_loss_pct: 'ICMP packet loss', udp_rtt_ms: 'UDP echo RTT', packet_loss_pct: 'UDP echo loss', http_total_ms: 'HTTPS response time'} as Record<string,string>)[metric] || title(metric.replace(/_(ms|pct)$/, ''))} ${value.toFixed(1)} ${metric.endsWith('_pct') ? '%' : 'ms'}`).join(' · ')}</small></li>)}</ul>
            : <p>No approved synthetic checks are assigned to this site.</p>}
          <h3>Active incidents</h3>
          {selected.incidents.length ? <ul>{selected.incidents.map((item) =>
            <li key={item.incident_id}><button className="link-button" onClick={() => navigate('events', 'incidents', item.incident_id)}>{item.title}</button> · Severity {item.severity}</li>)}</ul>
            : <p>No scoped active incident evidence in this window.</p>}
          <details><summary>Device inventory</summary><ul>{selected.devices.map((device) =>
            <li key={device.device_id}><button className="link-button" onClick={() => navigate('devices', 'inventory', device.device_id)}>{device.name}</button> · {title(device.device_role)}
              {device.source && <small className="synthetic-measures">{device.source} · {title(device.status)} · {time(device.observed_at)}</small>}</li>)}</ul></details>
          <div className="assurance-filters">
            <button className="btn btn-secondary" onClick={() => navigate('devices', 'topology')}>Network topology</button>
            <button className="btn btn-secondary" onClick={() => navigate('cloud', 'teams')}>Teams assurance</button>
          </div>
        </> : <><h2>Site evidence</h2><p>Select a site to inspect its monitoring coverage.</p></>}
      </section>
    </div>
    </div>
  </div>;
}

function SiteList({ sites, select, selected }: { sites: Site[]; select: (id: string) => void; selected: string | null }) {
  return <ul className="world-map-site-list">{sites.map((site) => <li key={site.site_id}>
    <button className="link-button" aria-pressed={site.site_id === selected} onClick={() => select(site.site_id)}>{site.name}</button>
    <span>{title(site.status)}</span>
  </li>)}</ul>;
}

function SiteApproval({ site, authorization, fixture, onSaved }: { site?: Site; authorization?: string; fixture: boolean; onSaved: () => void }) {
  const [error, setError] = useState('');
  if (!site) return <p>Select a registered site to approve coordinates.</p>;
  return <details><summary>Approve site coordinates</summary>
    <form className="synthetic-config" onSubmit={async (event) => {
      event.preventDefault();
      const fields = new FormData(event.currentTarget);
      try {
        const res = await fetch('/api/v1/geography/approve', {
          method: 'POST', headers: { 'Content-Type': 'application/json', ...(authorization ? { Authorization: authorization } : {}) },
          body: JSON.stringify({ ...Object.fromEntries(fields), site_id: site.site_id,
            latitude: Number(fields.get('latitude')), longitude: Number(fields.get('longitude')) }),
        });
        if (!res.ok) throw new Error((await res.json()).error || 'Location approval failed');
        onSaved();
      } catch (failure) {
        setError(failure instanceof Error ? failure.message : 'Location approval failed');
      }
    }}>
      <label>Latitude <input type="number" step="any" name="latitude" min={-90} max={90} defaultValue={site.coordinates?.[1]} required /></label>
      <label>Longitude <input type="number" step="any" name="longitude" min={-180} max={180} defaultValue={site.coordinates?.[0]} required /></label>
      <label>Environment <select name="environment" defaultValue={site.environment || (fixture ? 'fixture' : 'production')}>
        {(fixture ? ['fixture'] : ['production', 'staging', 'lab', 'synthetic_lab']).map((scope) => <option key={scope}>{scope}</option>)}
      </select></label>
      <label>Site type <select name="site_type" defaultValue={site.site_type || 'office'}>
        {['office', 'data_center', 'regional_probe', 'operations', 'other'].map((type) => <option key={type} value={type}>{title(type)}</option>)}
      </select></label>
      <label>Precision <select name="precision" defaultValue={site.precision || 'city'}>
        {['facility', 'city', 'region'].map((precision) => <option key={precision}>{precision}</option>)}
      </select></label>
      <label>Coordinate source <input name="provenance" defaultValue={site.provenance || ''} required maxLength={240} /></label>
      <button className="btn btn-primary">Approve coordinates</button>
      {error && <p role="alert">{error}</p>}
    </form>
  </details>;
}
