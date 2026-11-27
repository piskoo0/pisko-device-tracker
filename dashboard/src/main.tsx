import { useCallback, useEffect, useRef, useState } from 'react';
import type { FormEvent } from 'react';
import { createRoot } from 'react-dom/client';
import L from 'leaflet';
import 'leaflet/dist/leaflet.css';
import './theme.css';

type Reading = { id: string; device: string; timestamp: number; kind: string; status: string; os: string; battery: number | null; latitude: number | null; longitude: number | null; accuracy: number | null; source?: 'windows' | 'ip' | null };
type Fix = Reading & { latitude: number; longitude: number; accuracy: number };
type Device = { id: string; name: string; online: boolean; revoked: boolean; status: string; seen: number | null; latest: Reading | null; fix: Fix | null };
type Entry = { timestamp: number; kind: string; detail: string };
type Fence = { id: string; name: string; latitude: number; longitude: number; radius: number };
type Preferences = { retention_days: number; notifications: boolean };
type Data = { devices: Device[]; history: Reading[]; events: Entry[]; fences: Fence[]; settings: Preferences };
const pages = ['Overview', 'Live Map', 'My Devices', 'Location History', 'USB Management', 'Geofencing', 'Notifications', 'Security', 'Settings'];
const icons = ['◫', '⌖', '▣', '◷', '◇', '◎', '◉', '⬡', '⚙'];
const stamp = (value: number | null) => value ? new Date(value * 1000).toLocaleString() : 'Never';
const label = (value: string) => value.replaceAll('_', ' ');
const emptyData: Data = { devices: [], history: [], events: [], fences: [], settings: { retention_days: 30, notifications: true } };
const eventTypes = new Set(['activation', 'usb_removed']);

async function api<T>(path: string, token = '', method = 'GET', body?: object): Promise<T> {
  const response = await fetch('/api/' + path, {
    method, cache: 'no-store', headers: {
      ...(token ? { Authorization: 'Bearer ' + token } : {}),
      ...(body ? { 'Content-Type': 'application/json' } : {}),
    }, body: body ? JSON.stringify(body) : undefined,
  });
  if (!response.ok) {
    const error = await response.json().catch(() => ({}));
    const message = typeof error.detail === 'string' ? error.detail : 'Request failed (' + response.status + ')';
    throw Object.assign(new Error(message), { status: response.status });
  }
  return response.json();
}

function MapPanel({ devices, fences }: { devices: Device[]; fences: Fence[] }) {
  const container = useRef<HTMLDivElement>(null);
  const map = useRef<L.Map | null>(null);
  const markers = useRef<L.LayerGroup | null>(null);
  const fitted = useRef(false);
  const [tiles, setTiles] = useState(false);
  useEffect(() => {
    const instance = L.map(container.current!, { attributionControl: true }).setView([20, 0], 2);
    map.current = instance;
    markers.current = L.layerGroup().addTo(instance);
    return () => { instance.remove(); map.current = null; };
  }, []);
  useEffect(() => {
    if (!map.current || !tiles) return;
    const layer = L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
      maxZoom: 19, attribution: '© OpenStreetMap contributors',
    }).addTo(map.current);
    return () => { layer.remove(); };
  }, [tiles]);
  useEffect(() => {
    if (!markers.current || !map.current) return;
    markers.current.clearLayers();
    const bounds: L.LatLngExpression[] = [];
    for (const device of devices) {
      const fix = device.fix;
      if (!fix) continue;
      const position: L.LatLngExpression = [fix.latitude, fix.longitude];
      const color = device.status === 'stale' ? '#9ca8b7' : device.status === 'approximate' ? '#e7ab60' : '#62dbb7';
      const popup = document.createElement('div');
      popup.textContent = device.name + ' · ' + device.status + ' · ' + stamp(fix.timestamp);
      L.circle(position, { radius: fix.accuracy, color, fillOpacity: 0.15, weight: 1 }).addTo(markers.current);
      L.circleMarker(position, { radius: 7, color, fillOpacity: 0.9 }).bindPopup(popup).addTo(markers.current);
      bounds.push(position);
    }
    for (const fence of fences) {
      L.circle([fence.latitude, fence.longitude], { radius: fence.radius, color: '#8c91ff', dashArray: '5 5', fillOpacity: 0.08 }).addTo(markers.current);
    }
    if (bounds.length && !fitted.current) {
      map.current.fitBounds(L.latLngBounds(bounds), { maxZoom: 14, padding: [28, 28] });
      fitted.current = true;
    }
  }, [devices, fences]);
  function fitDevices() {
    const positions = devices.flatMap(d => d.fix ? [L.latLng(d.fix.latitude, d.fix.longitude)] : []);
    if (positions.length) map.current?.fitBounds(L.latLngBounds(positions), { maxZoom: 14, padding: [28, 28] });
  }
  return <section className="map-panel panel"><div className="map-top"><div><h2>Reported locations</h2><p>{devices.filter(d => d.fix).length} devices with a position</p></div>
    <div className="map-actions"><button onClick={fitDevices} disabled={!devices.some(d => d.fix)}>Fit devices</button><button onClick={() => setTiles(!tiles)}>{tiles ? 'Hide OpenStreetMap' : 'Load OpenStreetMap'}</button></div></div>
    <div className="map" ref={container} aria-label="Device location map" />
    {!devices.some(d => d.fix) && <div className="map-empty">Waiting for a device to report a location</div>}
    <div className="legend"><span>● Precise</span><span>● Approximate</span><span>● Stale</span><span>○ Unavailable</span></div></section>;
}

function App() {
  const [token, setToken] = useState('');
  const [page, setPage] = useState(0);
  const [menu, setMenu] = useState(false);
  const session = useRef(token);
  session.current = token;
  const [error, setError] = useState('');
  const [light, setLight] = useState(() => localStorage.getItem('pisko-theme') === 'light');
  const [busy, setBusy] = useState(false);
  const [data, setData] = useState<Data>(emptyData);
  const [code, setCode] = useState('');
  const [deviceId, setDeviceId] = useState('');
  const [historyRows, setHistoryRows] = useState<Reading[]>([]);
  const refresh = useCallback(async () => {
    if (!token) return;
    try {
      const [devices, history, events, fences, settings] = await Promise.all([
        api<Device[]>('devices', token), api<Reading[]>('history', token), api<Entry[]>('events', token),
        api<Fence[]>('fences', token), api<Preferences>('settings', token),
      ]);
      if (session.current === token) setData({ devices, history, events, fences, settings });
    } catch (e) {
      if (session.current !== token) return;
      if ((e as { status: number }).status === 401) { setToken(''); setData(emptyData); }
      setError((e as Error).message);
    }
  }, [token]);
  useEffect(() => {
    void refresh();
    const visible = () => { if (!document.hidden) void refresh(); };
    const timer = setInterval(visible, 30000);
    document.addEventListener('visibilitychange', visible);
    return () => { clearInterval(timer); document.removeEventListener('visibilitychange', visible); };
  }, [refresh]);
  useEffect(() => {
    document.documentElement.dataset.theme = light ? 'light' : 'dark';
    localStorage.setItem('pisko-theme', light ? 'light' : 'dark');
  }, [light]);
  useEffect(() => { setHistoryRows([]); }, [deviceId]);
  const move = (next: number) => { setPage(next); setMenu(false); setError(''); setCode(''); };
  async function run(action: () => Promise<unknown>, reload = true) {
    setError(''); setBusy(true);
    try { await action(); if (reload) await refresh(); }
    catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }
  function login(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    void run(async () => {
      const result = await api<{ token: string }>('login', '', 'POST', { password: form.get('password'), code: form.get('code') });
      setToken(result.token); setPage(0);
    }, false);
  }
  const alert = error && <div className="error" role="alert">{error}</div>;
  if (!token) return <main className="signin"><form className="panel signcard" onSubmit={login}>
    <div className="brand"><span className="brand-icon">⌖</span><strong>PISKO Device Tracker</strong></div>
    <h1>Owner sign-in</h1>{alert}
    <label>Passphrase<input name="password" type="password" autoComplete="current-password" required /></label>
    <label>Authenticator code<input name="code" inputMode="numeric" autoComplete="one-time-code" pattern="[0-9]{6}" required /></label>
    <button className="primary" disabled={busy}>Sign in</button></form></main>;
  const cards = <div className="device-grid">{data.devices.length === 0 && <p className="empty">Enroll your first PC from My Devices.</p>}
    {data.devices.map(d => <article className="panel device" key={d.id}>
      <div className="device-top"><div className="device-icon">▣</div><span className={'pill ' + (d.online ? 'online' : '')}>{d.revoked ? 'Revoked' : d.online ? 'Online' : 'Offline'}</span></div>
      <h3>{d.name}</h3><p>{d.latest?.os ?? 'Awaiting first report'}</p>
      <dl><div><dt>Location</dt><dd>{d.status}{d.fix && ' · ±' + Math.round(d.fix.accuracy) + ' m' + (d.fix.source === 'ip' ? ' · IP estimate' : '')}</dd></div>
      <div><dt>Last fix</dt><dd>{stamp(d.fix?.timestamp ?? null)}</dd></div>
      <div><dt>Battery</dt><dd>{d.latest?.battery != null ? Math.round(d.latest.battery) + '%' : 'Unavailable'}</dd></div></dl>
      {page === 2 && !d.revoked && <button disabled={busy} onClick={() => { if (confirm('Revoke ' + d.name + '?')) void run(() => api('devices/' + d.id, token, 'DELETE')); }}>Revoke device</button>}
    </article>)}</div>;
  const entries = (rows: Entry[], empty: string) => <section className="panel event-list">{rows.length ? rows.map((event, i) => <div className="event" key={i}><strong>{label(event.kind)}</strong><span>{event.detail}</span><time>{stamp(event.timestamp)}</time></div>) : <p className="empty">{empty}</p>}</section>;
  const filteredHistory = data.history.filter(row => !deviceId || row.device === deviceId);
  const shownHistory = [...new Map([...filteredHistory, ...historyRows].map(row => [row.device + row.id, row])).values()];
  return <div className="shell">
    <aside className={menu ? "menu-open" : ""}><div className="sidebar-header"><div className="brand"><span className="brand-icon">⌖</span><div><strong>PISKO</strong><small>Device Tracker</small></div></div><button className="menu-button" aria-expanded={menu} aria-controls="dashboard-nav" onClick={() => setMenu(!menu)}>{menu ? "Close menu" : "Menu"}</button></div>
      <nav id="dashboard-nav" aria-label="Dashboard">{pages.map((name, i) => <button key={name} className={page === i ? 'selected' : ''} aria-current={page === i ? 'page' : undefined} onClick={() => move(i)}><span aria-hidden>{icons[i]}</span>{name}</button>)}</nav>
      <div className="sidebar-footer"><button onClick={() => setLight(!light)}>{light ? 'Dark mode' : 'Light mode'}</button><button onClick={() => void run(async () => { await api('logout', token, 'POST'); setToken(''); setData(emptyData); setCode(''); setHistoryRows([]); setDeviceId(''); }, false)}>Sign out</button></div>
    </aside>
    <main className="content"><header><div><h1>{pages[page]}</h1><p>{['Device status and last reported positions', 'Explore locations reported by your devices', 'Manage authorized computers and enrollment', 'Browse reports in reverse chronological order', 'Review activation and removal events', 'Monitor arrival and departure from defined areas', 'Review your device alerts', 'Review account and device activity', 'Manage your dashboard preferences'][page]}</p></div><button onClick={() => void refresh()} disabled={busy}>Refresh</button></header>{alert}
      {page === 0 && <><section className="stats">{[['Enrolled',data.devices.filter(d=>!d.revoked).length],['Online',data.devices.filter(d=>d.online).length],['Current locations',data.devices.filter(d=>['precise','approximate'].includes(d.status)).length]].map(([name,count]) => <div className="panel stat" key={name}><span>{name}</span><strong>{count}</strong></div>)}</section><MapPanel devices={data.devices} fences={data.fences} /><h2>My Devices</h2>{cards}</>}
      {page === 1 && <MapPanel devices={data.devices} fences={data.fences} />}
      {page === 2 && <><section className="panel section"><h2>Enroll a computer</h2><p>Generate a code, then enter it in the Windows tracker. The code expires in ten minutes.</p><button className="primary" disabled={busy} onClick={() => void run(async () => setCode((await api<{code:string}>('enrollment', token, 'POST')).code), false)}>Generate enrollment code</button>{code && <input aria-label="Enrollment code" className="enrollment-code" value={code} readOnly onFocus={e => e.target.select()} />}</section>{cards}</>}
      {page === 3 && <section className="panel section"><label>Device<select value={deviceId} onChange={e => setDeviceId(e.target.value)}><option value="">All devices</option>{data.devices.map(d => <option key={d.id} value={d.id}>{d.name}</option>)}</select></label>{shownHistory.map(row => <div className="event" key={row.device + row.id}><strong>{data.devices.find(d=>d.id===row.device)?.name ?? 'Device'}</strong><span>{label(row.kind === 'position' ? row.status : row.kind)}{row.latitude != null && ' · ' + row.latitude.toFixed(5) + ', ' + row.longitude!.toFixed(5) + ' · ±' + Math.round(row.accuracy!) + ' m'}</span><time>{stamp(row.timestamp)}</time></div>)}{!shownHistory.length && <p>No reports in this view.</p>}<button disabled={busy} onClick={() => void run(async () => {
        const query = new URLSearchParams(); if (deviceId) query.set('device', deviceId);
        if (shownHistory.length) query.set('before', String(shownHistory.at(-1)!.timestamp));
        const rows = await api<Reading[]>('history?' + query, token);
        if (!rows.length) setError('No older reports are available.');
        setHistoryRows(previous => [...previous, ...rows]);
      }, false)}>Load older reports</button></section>}
      {page === 4 && <>{entries(data.events.filter(e => eventTypes.has(e.kind)), 'No activation events reported.')}<p>Use Register USB or Revoke USB in the Windows tracker to manage keys on that PC.</p></>}
      {page === 5 && <><form className="panel section" onSubmit={e => {e.preventDefault(); const form = e.currentTarget; const values = new FormData(form); void run(async () => {
        await api('fences', token, 'POST', { name: values.get('name'), latitude: Number(values.get('latitude')), longitude: Number(values.get('longitude')), radius: Number(values.get('radius')) }); form.reset();
      });}}><h2>Add a geofence</h2><div className="form-grid"><label>Name<input required maxLength={80} name="name" /></label><label>Latitude<input required type="number" name="latitude" min="-90" max="90" step="any" /></label><label>Longitude<input required type="number" name="longitude" min="-180" max="180" step="any" /></label><label>Radius (meters)<input required type="number" name="radius" min="50" max="100000" /></label></div><button className="primary" disabled={busy}>Add geofence</button></form>
      <section className="panel section">{data.fences.length ? data.fences.map(f => <div className="event" key={f.id}><strong>{f.name}</strong><span>{f.latitude}, {f.longitude} · {f.radius} m</span><button disabled={busy} onClick={() => void run(() => api('fences/' + f.id, token, 'DELETE'))}>Remove</button></div>) : <p>No geofences configured.</p>}</section></>}
      {page === 6 && entries(data.events.filter(e => e.kind.startsWith('geofence_')), 'No geofence alerts.')}
      {page === 7 && entries(data.events, 'No audit events recorded.')}
      {page === 8 && <form className="panel section" key={JSON.stringify(data.settings)} onSubmit={e => {e.preventDefault(); const form = new FormData(e.currentTarget); void run(() => api('settings', token, 'PUT', { retention_days: Number(form.get('retention')), notifications: form.has('notifications') }));}}>
        <label>History retention (days)<input type="number" name="retention" min="1" max="90" defaultValue={data.settings.retention_days} required /></label><label className="inline"><input type="checkbox" name="notifications" defaultChecked={data.settings.notifications} />Geofence notifications</label>
        <button className="primary" disabled={busy}>Save settings</button></form>}
    </main>
  </div>;
}
createRoot(document.getElementById('root')!).render(<App />);
