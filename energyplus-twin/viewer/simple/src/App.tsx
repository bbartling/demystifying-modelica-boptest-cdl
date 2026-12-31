import { useEffect, useMemo, useRef, useState } from 'react';
import Building from './Building';
import { at, clock, type Day, degrees, first, isDark, loadBuildings, loadDay, loadModel, type Model, plain, power, rangeOf, roomPoints, type Season, sky, sun, tint, type Unit } from './data';
import Duo from './Duo';
import { get, type Live, type Minute, miss, roomSensors, send, trend } from './link';
import { plantOf } from './plant';
import System, { flowText } from './System';

const kept = <T extends string>(key: string, other: T) => (localStorage.getItem(`simple-${key}`) as T | null) ?? other;
const DAY_S = 30; // a day plays in half a minute

/** The day of one value. Moving over it moves the clock. */
function Curve({ day, name, low, high, t, onTime }: { day: Day; name: string; low?: string; high?: string; t: number; onTime: (t: number) => void }) {
  const W = 288, H = 84, s = day.series[name], n = s.length - 1;
  const band = [low, high].map((p) => (p ? day.series[p] : undefined));
  const all = [...s, ...(band[0] && band[1] ? [...band[0], ...band[1]] : [])].filter((v): v is number => v !== null);
  const lo = Math.min(...all), hi = Math.max(...all), pad = Math.max((hi - lo) * 0.12, 0.05), y = (v: number) => H - ((v - lo + pad) / (hi - lo + 2 * pad)) * H, x = (i: number) => (i / n) * W;
  const path = (list: (number | null)[]) => list.map((v, i) => (v === null ? '' : `${i && list[i - 1] !== null ? 'L' : 'M'}${x(i).toFixed(1)} ${y(v).toFixed(1)}`)).join('');
  const here = at(day, name, t);
  const seek = (e: React.PointerEvent) => { const r = e.currentTarget.getBoundingClientRect(); onTime(Math.min(1439, Math.max(0, ((e.clientX - r.left) / r.width) * 1440))); };
  return (
    <svg className="curve" viewBox={`0 0 ${W} ${H}`} onPointerDown={(e) => { e.currentTarget.setPointerCapture(e.pointerId); seek(e); }} onPointerMove={(e) => { if (e.buttons) seek(e); }}>
      {band[0] && band[1] && <path className="band" d={`${path(band[1])}${[...band[0]].map((v, i) => [v, i] as const).reverse().map(([v, i]) => (v === null ? '' : `L${x(i).toFixed(1)} ${y(v).toFixed(1)}`)).join('')}Z`} />}
      <path className="trace" d={path(s)} />
      <path className="now" d={`M${(t / 1440) * W} 0V${H}`} />
      {here !== null && <circle cx={(t / 1440) * W} cy={y(here)} r="4.5" />}
    </svg>
  );
}

export default function App() {
  const [list, setList] = useState<{ id: string; name: string }[]>([]);
  const [id, setId] = useState<string | null>(null);
  const [model, setModel] = useState<Model | null>(null);
  const [season, setSeason] = useState<Season>(kept('season', 'summer'));
  const [day, setDay] = useState<Day | null>(null);
  const [wait, setWait] = useState<number | null>(null);
  const [error, setError] = useState('');
  const [again, setAgain] = useState(0);
  const [screen, setScreen] = useState<'building' | 'system'>('building');
  const [unit, setUnit] = useState<Unit>(kept('unit', 'F'));
  const [t, setT] = useState(9 * 60);
  const [play, setPlay] = useState(false);
  const [room, setRoom] = useState<number | null>(null);
  const [part, setPart] = useState<string | null>(null);
  const [roof, setRoof] = useState(false);
  const [level, setLevel] = useState<number | null>(null);
  const [menu, setMenu] = useState(false), [bare, setBare] = useState(false), [over, setOver] = useState(false);
  const load = async (file: File | undefined) => {
    setOver(false); setMenu(false);
    if (!file) return;
    try { await send('package', JSON.parse(await file.text())); setError(''); localStorage.removeItem('simple-building'); setId(null); location.hash = ''; setAgain((a) => a + 1); } catch (e) { setError(e instanceof SyntaxError ? 'This is no building package' : String((e as Error).message)); }
  };
  const opener = <label className="load">Load a building<input type="file" accept=".building,.json" onChange={(e) => { void load(e.target.files?.[0]); e.target.value = ''; }} /></label>;
  useEffect(() => { Object.entries({ season, unit, ...(id ? { building: id } : {}) }).forEach(([k, v]) => localStorage.setItem(`simple-${k}`, v)); }, [season, unit, id]);

  useEffect(() => { loadBuildings().then((b) => { setList(b); setBare(!b.length); if (b.length) setId(b.find((x) => x.id === (location.hash.slice(1) || kept('building', '')))?.id ?? b[0].id); }, (e) => setError(String(e.message ?? e))); }, [again]);
  useEffect(() => {
    if (!id) return;
    let alive = true;
    setModel(null); setDay(null); setRoom(null); setPart(null); setError('');
    loadModel(id).then((m) => {
      if (!alive) return;
      const floors = [...new Set(m.zones.map((z) => z.floor))];
      setLevel(floors.length > 1 ? Math.max(...floors) : null);
      setModel(m);
    }, (e) => alive && setError(String(e.message ?? e)));
    return () => { alive = false; };
  }, [id, again]);
  useEffect(() => {
    if (!id) return;
    let alive = true;
    setWait(0);
    loadDay(id, season, (p) => alive && setWait(p), () => alive).then((d) => { if (alive && d) { setDay(d); setWait(null); } }, (e) => { if (alive) { setWait(null); setError(String(e.message ?? e)); } });
    return () => { alive = false; };
  }, [id, season, again]);

  const [link, setLink] = useState<Live | null>(null);
  const [now, setNow] = useState(false); // the screen shows the sensors instead of a simulated day
  const [sensors, setSensors] = useState<Record<number, Minute[]>>({});
  const chosen = useRef(false);
  useEffect(() => {
    if (!id || !model) return;
    let alive = true;
    chosen.current = false;
    setLink(null); setSensors({}); setNow(false);
    const read = async () => {
      try {
        const l = await get<Live>(`${id}/live`), rows: Record<number, Minute[]> = {};
        if (l.state !== 'off' && l.state !== 'other') await Promise.all(roomSensors(l).slice(0, 80).map(async (p) => {
          const zone = model.zones.findIndex((z) => p.twin === 'zone_temp_c' || p.twin === `${z.id.slice(z.id.indexOf(':') + 1)}.temp_c`);
          if (zone >= 0) rows[zone] = await trend(id, p.point);
        }));
        if (!alive) return;
        setLink(l); setSensors(l.state === 'other' ? {} : rows);
        const any = Object.values(rows).some((r) => r.some((m) => m.measured !== null));
        if (!any) setNow(false); else if (!chosen.current) { chosen.current = true; setNow(true); }
      } catch { if (alive) setLink((l) => l && { ...l, state: 'silent' }); }
    };
    read();
    const timer = setInterval(read, 15000);
    return () => { alive = false; clearInterval(timer); };
  }, [id, model]);
  const newest = (z: number) => { const r = sensors[z]?.filter((m) => m.measured !== null); return r?.length ? r[r.length - 1] : null; };
  const canLive = Object.keys(sensors).some((z) => newest(Number(z)));

  const last = useRef(0);
  useEffect(() => {
    if (!play) return;
    let frame = 0;
    last.current = performance.now();
    const step = (now: number) => {
      if (now - last.current > 30) { const d = (now - last.current) / 1000; last.current = now; setT((x) => (x + (Math.min(d, 0.2) * 1440) / DAY_S) % 1440); }
      frame = requestAnimationFrame(step);
    };
    frame = requestAnimationFrame(step);
    return () => cancelAnimationFrame(frame);
  }, [play]);
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if (e.key === 'Escape') { setRoom(null); setPart(null); setMenu(false); } else if (e.key === ' ' && !(e.target as HTMLElement).closest('button')) { e.preventDefault(); setPlay((p) => !p); }
    };
    addEventListener('keydown', key);
    return () => removeEventListener('keydown', key);
  }, []);

  const range = useMemo(() => (model && !now ? rangeOf(day, model.zones) : { low: 18, high: 26 }), [day, model, now]);
  const readings = now && model ? model.zones.map((_, z) => newest(z)?.measured ?? null) : null;
  const plant = useMemo(() => (model ? plantOf(model, day) : null), [model, day]);
  const where = model?.place.latitude ?? 42, date = day?.date ?? (season === 'winter' ? '2026-01-15' : '2026-07-15');
  const clockNow = new Date(Date.now() + ((model?.place.longitude ?? -88) / 15) * 3600000), minute = clockNow.getUTCHours() * 60 + clockNow.getUTCMinutes();
  const light = now ? sun(clockNow.toISOString().slice(0, 10), minute, where) : sun(date, t, where), dark = isDark(light.height);
  const track = useMemo(() => `linear-gradient(90deg, ${Array.from({ length: 49 }, (_, i) => `${sky(sun(date, i * 30, where).height)} ${((i / 48) * 100).toFixed(1)}%`).join(',')})`, [date, where]);
  const floors = model ? [...new Set(model.zones.map((z) => z.floor))].sort((a, b) => b - a) : [];
  const outside = at(day, first(day, 'site.outdoor_temp_c', 'outdoor_temp_c'), t);
  const pickRoom = (z: number | null) => { setRoom(z); setPart(null); };

  const card = () => {
    if (!model || !day) return null;
    if (room !== null && now) {
      const m = newest(room), off = miss(sensors[room] ?? []);
      return { title: plain(model.zones[room].name), big: m ? degrees(m.measured, unit, 1) : 'No sensor', word: '', color: '', facts: (m ? [['Model', degrees(m.simulated, unit, 1)], ...(off ? [['Usually apart', `${(off.size * (unit === 'F' ? 1.8 : 1)).toFixed(1)}°`]] : [])] : []) as [string, string][], rows: sensors[room], curve: undefined, low: undefined, high: undefined, close: () => setRoom(null) };
    }
    if (room !== null) {
      const p = roomPoints(day, model.zones[room]), temp = at(day, p.temp, t), heat = at(day, p.heat, t) ?? 0, cool = at(day, p.cool, t) ?? 0, warms = heat > 20 && (temp ?? 0) < (at(day, p.low, t) ?? 99) + 1; // warm supply air into a room that is warm already is no call for heat
      return { title: plain(model.zones[room].name), big: degrees(temp, unit, 1), word: warms ? 'Heating' : cool > 20 ? 'Cooling' : 'Resting', color: warms ? '#e2622b' : cool > 20 ? '#2f7fc1' : '#8d8a82', facts: [] as [string, string][], rows: undefined, curve: p.temp, low: p.low, high: p.high, close: () => setRoom(null) };
    }
    const n = plant?.nodes.find((x) => x.id === part);
    if (!n) return null;
    const water = n.kind === 'chiller' || n.kind === 'boiler';
    const facts = n.extra.flatMap(([label, point, kind]): [string, string][] => { const v = at(day, first(day, point ?? ''), t); return v === null ? [] : [[label, kind === 'temp' ? degrees(v, unit) : kind === 'flow' ? flowText(v, water, unit) : power(v)]]; });
    const main = n.main ?? (water ? n.extra[0]?.[1] : undefined), v = at(day, main, t);
    return { title: n.label, big: n.kind === 'outdoor' || (water && !n.main) ? degrees(v, unit) : n.kind === 'pump' ? flowText(v, true, unit) : main ? power(v) : '', word: '', color: '', facts, rows: undefined, curve: main && day.series[main] ? main : undefined, low: undefined, high: undefined, close: () => setPart(null) };
  };
  const c = card();
  return (
    <main onDragOver={(e) => { if (e.dataTransfer.types.includes('Files')) { e.preventDefault(); setOver(true); } }} onDragLeave={(e) => { if (e.target === e.currentTarget || !e.relatedTarget) setOver(false); }} onDrop={(e) => { e.preventDefault(); void load(e.dataTransfer.files[0]); }} data-dark={dark || undefined} style={{ background: `radial-gradient(120% 90% at 50% 35%, ${sky(light.height)}, color-mix(in srgb, ${sky(light.height)} 82%, #6d6256))` }}>
      {model && plant && (
        <>
          <Building key={model.id} model={model} day={day} t={t} range={range} unit={unit} picked={room} onPick={pickRoom} roof={roof} readings={readings} level={level} active={screen === 'building'} light={light} />
          <System key={`s-${model.id}`} model={model} plant={plant} day={day} t={t} range={range} unit={unit} picked={room} onPick={pickRoom} part={part} onPart={(p) => { setPart(p); setRoom(null); }} active={screen === 'system'} />
        </>
      )}
      {over && <div className="drop">Drop it</div>}
      {bare && !error && <div className="center"><p className="hello">Load the building from the office</p>{opener}</div>}
      {!model && !error && !bare && <div className="center"><span className="dots" /></div>}
      {error && <div className="center"><p>{error}</p><button onClick={() => { setError(''); setAgain(again + 1); }}>Try again</button></div>}

      <header>
        <div className="which">
          <button className="title" aria-expanded={menu} disabled={!list.length} onClick={() => setMenu(!menu)}>{list.find((b) => b.id === id)?.name ?? ''}{list.length > 0 && <svg viewBox="0 0 12 8"><path d="M1 1l5 5 5-5" /></svg>}</button>
          {link && <p className="link" data-state={link.state}><i />{link.state === 'off' ? `Not linked · simulated${model?.calibration?.pass ? '' : ' · not calibrated'}` : link.state === 'other' ? 'Office has a newer model' : link.state === 'silent' ? 'No readings' : link.state === 'warming' && !canLive ? 'Warming up' : link.practice ? 'Practice link' : 'Linked'}</p>}
          {menu && <div className="menu">{list.map((b) => <button key={b.id} aria-current={b.id === id || undefined} onClick={() => { setId(b.id); setMenu(false); }}>{b.name}</button>)}{opener}</div>}
        </div>
        <nav>{(['building', 'system'] as const).map((s) => <button key={s} aria-pressed={screen === s} onClick={() => { setScreen(s); if (s === 'system') setNow(false); }}>{s === 'building' ? 'Building' : 'System'}</button>)}</nav>
        <div className="end">
          <button onClick={() => setUnit(unit === 'F' ? 'C' : 'F')} aria-label="Change between Fahrenheit and Celsius">°{unit}</button>
        </div>
      </header>

      {screen === 'building' && model && (
        <aside>
          {floors.length > 1 && floors.map((f, i) => <button key={f} aria-pressed={level === f} onClick={() => { setLevel(f); setRoom(null); }}>{floors.length - i}</button>)}
          <button aria-pressed={roof} aria-label="Roof" onClick={() => setRoof(!roof)}><svg viewBox="0 0 24 24"><path d="M3 12L12 5l9 7M6 11v8h12v-8" /></svg></button>
        </aside>
      )}

      {c && (
        <section className="card" data-low={screen === 'system' || undefined} key={c.title}>
          <button className="close" onClick={c.close} aria-label="Close">×</button>
          <h2>{c.title}</h2>
          {c.big && <p className="value">{c.big}{c.word && <em style={{ color: c.color }}>{c.word}</em>}</p>}
          {c.curve && day && <Curve day={day} name={c.curve} low={c.low} high={c.high} t={t} onTime={(x) => { setPlay(false); setT(x); }} />}
          {c.rows && <Duo rows={c.rows} />}
          {c.facts.length > 0 && <dl>{c.facts.map(([k, v]) => <div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}</dl>}
        </section>
      )}

      {model && (
        <footer data-now={now || undefined}>
          {now && <p className="live"><i />Now</p>}
          <button className="play" onClick={() => setPlay(!play)} disabled={!day} aria-label={play ? 'Pause' : 'Play the day'}><svg viewBox="0 0 24 24">{play ? <path d="M7 5h4v14H7zM13 5h4v14h-4z" /> : <path d="M8 5l12 7-12 7z" />}</svg></button>
          <div className="time">
            <div className="says"><b>{clock(t)}</b><span>{outside !== null && `${degrees(outside, unit)} outside`}</span></div>
            <input type="range" min={0} max={1439} value={t} aria-label="Time of day" style={{ background: track }} onChange={(e) => { setPlay(false); setT(Number(e.target.value)); }} />
          </div>
          <div className="season">{canLive && <button aria-pressed={now} onClick={() => { setNow(true); setPlay(false); setScreen('building'); }}>Live</button>}{(['winter', 'summer'] as const).map((s) => <button key={s} aria-pressed={!now && season === s} onClick={() => { setNow(false); setSeason(s); }}>{s === 'winter' ? 'Winter' : 'Summer'}</button>)}</div>
          <div className="scale"><span>{degrees(range.low, unit)}</span><i style={{ background: `linear-gradient(90deg, ${[0, 0.25, 0.5, 0.75, 1].map((x) => tint(range.low + x * (range.high - range.low), range)).join(',')})` }} /><span>{degrees(range.high, unit)}</span></div>
        </footer>
      )}
      {wait !== null && model && <div className="busy" role="status"><i style={{ width: `${Math.max(3, wait)}%` }} /><span>Simulating a {season} day</span></div>}
    </main>
  );
}
