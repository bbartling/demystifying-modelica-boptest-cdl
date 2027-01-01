import { useEffect, useMemo, useRef, useState } from 'react';
import Building, { Diamond, type Dial, type Physics } from './Building';
import { at, clock, type Day, degrees, first, isDark, slug, loadBuildings, loadDay, loadModel, type Model, plain, power, rangeOf, roomPoints, type Season, sky, sun, tint, turn, type Turned, type Unit } from './data';
import Duo from './Duo';
import { assumedOf, get, heldWhy, hold, isFresh, LIMIT_C, type Reading, type Took, zoneOf, type Live, type Minute, miss, type Pair, send, trend } from './link';
import { drawingOf, families, pointsOf, realOf } from './plant';
import Points from './Points';
import { surfacePoints } from './shape';
import System, { flowText } from './System';

const kept = <T extends string>(key: string, other: T) => (localStorage.getItem(`simple-${key}`) as T | null) ?? other;
const hour = (at: string | number) => { const d = new Date(at); return d.toLocaleString('en-US', { ...(Date.now() - d.getTime() > 43200000 ? { month: 'short', day: 'numeric' } : {}), hour: 'numeric', minute: '2-digit' }); };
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
  const [base, setDay] = useState<Day | null>(null);
  const [turned, setTurned] = useState<Turned>({}), [trial, setTrial] = useState<Day | null>(null), [trying, setTrying] = useState<number | null>(null);
  const day = trial ?? base;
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
  const [kind, setKind] = useState<string | null>(null), [which, setWhich] = useState<Record<string, string>>({});
  const [sorry, setSorry] = useState(''); // what became of new setpoints, when it is not simply done
  const [wide, setWide] = useState(innerWidth);
  useEffect(() => { const f = () => setWide(innerWidth); addEventListener('resize', f); return () => removeEventListener('resize', f); }, []);
  const [physical, setPhysical] = useState(true); // the values of EnergyPlus in the building
  const [asked, setAsked] = useState<{ to: [number, number] | null; sent: number } | null>(null); // a turned thermostat, until it answers
  const [menu, setMenu] = useState(false), [bare, setBare] = useState(false), [over, setOver] = useState(false);
  const load = async (file: File | undefined) => {
    setOver(false); setMenu(false);
    if (!file) return;
    try { await send('package', JSON.parse(await file.text())); setError(''); localStorage.removeItem('simple-building'); setId(null); location.hash = ''; setAgain((a) => a + 1); } catch (e) { setError(e instanceof SyntaxError ? 'This is no building package' : String((e as Error).message)); }
  };
  const opener = document.querySelector('meta[name="site-source"][content="packed"]') ? null : <label className="load">Load a building<input type="file" accept=".building,.json" onChange={(e) => { void load(e.target.files?.[0]); e.target.value = ''; }} /></label>;
  useEffect(() => { Object.entries({ season, unit, ...(id ? { building: id } : {}) }).forEach(([k, v]) => localStorage.setItem(`simple-${k}`, v)); }, [season, unit, id]);

  useEffect(() => { loadBuildings().then((b) => { setList(b); setBare(!b.length); if (b.length) setId(b.find((x) => x.id === (location.hash.slice(1) || kept('building', '')))?.id ?? b[0].id); }, (e) => setError(String(e.message ?? e))); }, [again]);
  useEffect(() => {
    if (!id) return;
    let alive = true;
    setModel(null); setDay(null); setTurned({}); setTrial(null); setRoom(null); setPart(null); setError(''); setKind(null); setWhich({}); setAsked(null);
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
    setWait(0); setTrial(null);
    loadDay(id, season, (p) => alive && setWait(p), () => alive).then((d) => { if (alive && d) { setDay(d); setWait(null); } }, (e) => { if (alive) { setWait(null); setError(String(e.message ?? e)); } });
    return () => { alive = false; };
  }, [id, season, again]);

  useEffect(() => { // a thermostat was turned: the day is simulated once more, a moment after the last press
    if (!id || !Object.keys(turned).length) { setTrial(null); setTrying(null); return; }
    let alive = true;
    setTrying(0);
    const timer = setTimeout(() => loadDay(id, season, (p) => alive && setTrying(p), () => alive, turned).then((d) => { if (alive && d) { setTrial(d); setTrying(null); } }, (e) => { if (alive) { setTrying(null); setTurned({}); setError(String(e.message ?? e)); } }), 900);
    return () => { alive = false; clearTimeout(timer); };
  }, [id, season, turned]);

  const [link, setLink] = useState<Live | null>(null), [heard, setHeard] = useState(0), [clockMs, setClockMs] = useState(Date.now()); // when the link answered last. Everything gets old by this clock, also when no answer comes
  useEffect(() => { const timer = setInterval(() => setClockMs(Date.now()), 5000); return () => clearInterval(timer); }, []);
  const [now, setNow] = useState(false); // the screen shows the sensors instead of a simulated day
  const [pairs, setPairs] = useState<Record<number, Pair>>({}), [rows, setRows] = useState<Minute[]>([]), [byGap, setByGap] = useState(false);
  const [said, setSaid] = useState<Reading[]>([]);
  const chosen = useRef(false), reread = useRef<() => void>(() => undefined), session = useRef<string | null>(null); // whose readings are on the screen. Nothing of one link is ever shown as another one
  useEffect(() => {
    if (!id || !model) return;
    let alive = true;
    chosen.current = false;
    let asking = 0, shown = 0;
    const forget = () => { chosen.current = false; setPairs({}); setSaid([]); setRows([]); setAsked(null); setNow(false); setByGap(false); };
    session.current = null;
    setLink(null); forget();
    const read = async () => {
      const mine = ++asking;
      try {
        const l = await get<Live>(`${id}/live`), found: Record<number, Pair> = {}, live = l.state !== 'off' && l.state !== 'other' ? await get<{ session: string | null; rooms: Pair[]; points: Reading[] }>(`${id}/now`) : { session: null, rooms: [], points: [] };
        for (const p of live.rooms) {
          const zone = zoneOf(model.zones, p.twin);
          if (zone >= 0) found[zone] = p;
        }
        if (!alive || mine < shown) return; // a late answer changes nothing
        const linked = l.state !== 'off' && l.state !== 'other', whose = linked ? l.raw.session ?? null : null;
        if (linked && live.session !== whose) return; // another link began between the two answers; the next look sees all of it
        shown = mine;
        if (whose !== session.current) { session.current = whose; forget(); }
        setLink(l); setPairs((old) => (linked ? { ...old, ...found } : {})); setSaid(live.points); setHeard(Date.now()); setClockMs(Date.now()); // a room that is not told any more keeps its last reading, with its time
        if (!linked) setNow(false); else if (Object.keys(found).length && !chosen.current) { chosen.current = true; setNow(true); }
      } catch { if (alive && mine > shown) { setLink((l) => l && { ...l, state: 'silent' }); setHeard(0); } }
    };
    read();
    reread.current = read;
    const timer = setInterval(read, 10000);
    return () => { alive = false; clearInterval(timer); };
  }, [id, model]);
  const answers = clockMs - heard < 45000, control = (answers && link?.control) || null, points = useMemo(() => (answers ? said : []), [answers, said]);
  const isNow = (z: number | null) => z !== null && !!pairs[z] && isFresh(pairs[z], clockMs), lives = Object.keys(pairs).filter((z) => isNow(Number(z))).length;
  useEffect(() => { // the live thermostat was turned: it is told once, a moment after the last press
    if (!id || !asked || asked.sent) return;
    const timer = setTimeout(() => hold(id, asked.to, session.current).catch((): Took => 'refused').then((took) => {
      const told = { taken: '', refused: 'The thermostat did not take it. Nothing was changed', unsure: 'Change not confirmed. Check the setpoints in a minute', replaced: 'Somebody else turned it at the same time' }[took];
      setAsked((a) => (a !== asked ? a : told ? null : { ...a, sent: Date.now() })); setSorry(told); setTimeout(() => reread.current(), 1500);
    }), 900);
    return () => clearTimeout(timer);
  }, [id, asked]);
  const canTurn = !!link?.control && !link.control.silent;
  useEffect(() => { if (!canTurn) setAsked((a) => (a && !a.sent ? null : a)); }, [canTurn]); // an order that waits ends with the thermostat that it was for
  useEffect(() => { if (!sorry) return; const timer = setTimeout(() => setSorry(''), 15000); return () => clearTimeout(timer); }, [sorry]);
  useEffect(() => { // it answered
    if (asked?.sent && control && (asked.to ? Math.abs(control.heat_c - asked.to[0]) + Math.abs(control.cool_c - asked.to[1]) < 0.02 : !control.held)) setAsked(null);
    else if (asked?.sent && clockMs - asked.sent > 150000) { setAsked(null); setSorry('Change not confirmed: the thermostat works with other setpoints'); }
  }, [asked, control, clockMs]);
  const canLive = Object.keys(pairs).length > 0, sensor = room !== null && now ? pairs[room]?.point : undefined;
  useEffect(() => {
    setRows([]);
    if (!id || !sensor) return;
    let alive = true;
    const read = () => trend(id, sensor).then((r) => alive && setRows(r), () => undefined);
    read();
    const timer = setInterval(read, 20000);
    return () => { alive = false; clearInterval(timer); };
  }, [id, sensor, link?.raw.session]);
  const gap = (p: Pair) => p.sensor - p.model, gapText = (c: number) => { const v = (c * (unit === 'F' ? 1.8 : 1)).toFixed(1).replace(/^-0\.0$/, '0.0'); return `${v.startsWith('-') ? v.replace('-', '\u2212') : `+${v}`}°`; };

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

  const range = useMemo(() => (now && byGap ? { low: -2.2, high: 2.2 } : model && !now ? rangeOf(day, model.zones) : { low: Math.floor(Math.min(18, ...Object.values(pairs).filter((p) => isFresh(p, clockMs)).map((p) => p.sensor))), high: Math.ceil(Math.max(26, ...Object.values(pairs).filter((p) => isFresh(p, clockMs)).map((p) => p.sensor))) }), [day, model, now, byGap, pairs, clockMs]);
  const readings = now && model ? model.zones.map((_, z) => (isNow(z) && !(byGap && pairs[z].held) ? (byGap ? gap(pairs[z]) : pairs[z].sensor) : null)) : null;
  const kinds = useMemo(() => (model ? families(model) : []), [model]);
  const family = kinds.find((f) => f.id === kind) ?? kinds[0] ?? null, item = family?.items.find((i) => i.id === which[family.id]) ?? family?.items[0] ?? null;
  const plant = useMemo(() => (model ? drawingOf(model, day, family, item) : null), [model, day, family, item]);
  const showRoom = (zone: number) => { // from the rooms of a big system to the box of one room
    const f = kinds.find((x) => x.id !== family?.id && x.items.some((i) => i.zone === zone));
    if (f) { setKind(f.id); setWhich((w) => ({ ...w, [f.id]: f.items.find((i) => i.zone === zone)!.id })); setPart(null); } else setRoom(zone);
  };
  const real = useMemo(() => (now && plant ? realOf(plant, points) : null), [now, plant, points]);
  const table = useMemo(() => (model && plant && screen === 'system' ? pointsOf(plant, model, day, t, real, control) : []), [model, plant, screen, day, t, real, control]);
  const physics = useMemo((): Physics[] => (model && physical ? surfacePoints(model).flatMap((s) => { const v = now ? at(real?.sim ?? null, s.name, 0) : at(day, s.name, t); return v === null || (s.name === 'roof_in_c' && !roof) ? [] : [{ key: s.name, name: s.label, at: s.at, value: degrees(v, unit) }]; }) : []), [model, physical, now, real, day, t, unit, roof]);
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
      const m = pairs[room], off = miss(rows), old = m && !isNow(room);
      return { title: plain(model.zones[room].name), big: old ? 'No reading now' : m ? '' : 'No sensor', word: '', color: '', facts: (old ? [['Last reading', degrees(m.sensor, unit, 1)], ['Read at', hour(m.at)]] : m ? [['Sensor', degrees(m.sensor, unit, 1)], ['Model', degrees(m.model, unit, 1)], ['Difference', m.held ? heldWhy(link) : gapText(gap(m))], ...(off ? [['Usually apart', gapText(off.size).slice(1)]] : [])] : []) as [string, string][], rows, curve: undefined, low: undefined, high: undefined, close: () => setRoom(null) };
    }
    if (room !== null) {
      const p = roomPoints(day, model.zones[room]), temp = at(day, p.temp, t), heat = at(day, p.heat, t) ?? 0, cool = at(day, p.cool, t) ?? 0, warms = heat > 20 && (temp ?? 0) < (at(day, p.low, t) ?? 99) + 1; // warm supply air into a room that is warm already is no call for heat
      return { title: plain(model.zones[room].name), big: degrees(temp, unit, 1), word: warms ? 'Heating' : cool > 20 ? 'Cooling' : 'Resting', color: warms ? '#e2622b' : cool > 20 ? '#2f7fc1' : '#8d8a82', facts: [] as [string, string][], rows: undefined, curve: p.temp, low: p.low, high: p.high, close: () => setRoom(null) };
    }
    const n = plant?.nodes.find((x) => x.id === part);
    if (!n) return null;
    if (real) return null; // the table says it
    const water = n.kind === 'chiller' || n.kind === 'boiler';
    const facts = n.extra.flatMap(([label, point, kind]): [string, string][] => { const v = at(day, first(day, point ?? ''), t); return v === null ? [] : [[label, kind === 'temp' ? degrees(v, unit) : kind === 'flow' ? flowText(v, water, unit) : power(v)]]; });
    const main = n.main ?? (water ? n.extra[0]?.[1] : undefined), v = at(day, main, t);
    return { title: n.label, big: n.kind === 'outdoor' || (water && !n.main) ? degrees(v, unit) : n.kind === 'pump' ? flowText(v, true, unit) : main ? power(v) : '', word: '', color: '', facts, rows: undefined, curve: main && day.series[main] ? main : undefined, low: undefined, high: undefined, close: () => setPart(null) };
  };
  const c = card();
  const sensorName = { practice: 'Practice sensor', bacnet: 'BACnet sensor', sensor: 'Linked sensor' }[link?.source ?? 'sensor'];
  const dial = (): Dial | null => {
    if (!model || room === null) return null;
    if (now && pairs[room] && !isNow(room)) return { big: '–', rows: [], note: `No reading since ${hour(pairs[room].at)}`, busy: null };
    if (now && pairs[room] && control && !control.silent && pairs[room].twin === 'zone_temp_c') {
      const [low, high] = asked?.to ?? [control.heat_c, control.cool_c], press = (which: 0 | 1, by: 1 | -1) => () => setAsked((a) => ({ to: turn(a?.to ?? [low, high], which, by, unit), sent: 0 }));
      const relay = (name: string) => { const v = real?.fresh(name) ?? null; return v === null ? null : v > 0; }, heat = relay('heat_relay'), cool = relay('cool_relay'), only = heat === null && cool === null && control.wants; // without a relay to read: what the thermostat wants
      return { big: degrees(pairs[room].sensor, unit, 1), rows: [{ name: 'Heat to', value: degrees(low, unit), up: press(0, 1), down: press(0, -1), tone: 'heat' }, { name: 'Cool to', value: degrees(high, unit), up: press(1, 1), down: press(1, -1), tone: 'cool' }],
        lamps: only ? [{ name: 'Wants heat', on: only.heat, tone: 'heat' }, { name: 'Wants cool', on: only.cool, tone: 'cool' }] : [{ name: 'Heat relay', on: heat, tone: 'heat' }, { name: 'Cool relay', on: cool, tone: 'cool' }],
        note: asked?.sent ? 'Takes up to a minute' : control.writes === 'practice' ? 'Practice sensor' : control.writes === 'nothing' ? 'Watch only, relays not switched' : sensorName, busy: asked && !asked.sent ? 50 : null };
    }
    if (now) return pairs[room] ? { big: degrees(pairs[room].sensor, unit, 1), rows: [{ name: 'Model', value: degrees(pairs[room].model, unit, 1), tone: '' }, { name: 'Difference', value: pairs[room].held ? '–' : gapText(gap(pairs[room])), tone: '' }], note: pairs[room].held ? heldWhy(link) : control?.silent ? 'The thermostat does not answer' : sensorName, busy: null } : null;
    const z = model.zones[room], p = roomPoints(day, z), key = slug(z.id), low = turned[key]?.[0] ?? at(day, p.low, t) ?? z.hold?.[0], high = turned[key]?.[1] ?? at(day, p.high, t) ?? z.hold?.[1];
    const press = (which: 0 | 1, by: 1 | -1) => (model.can_try && low != null && high != null ? () => setTurned((all) => ({ ...all, [key]: turn(all[key] ?? [low, high], which, by, unit) })) : undefined);
    const row = (name: string, v: number | null | undefined, which: 0 | 1, tone: string) => (v == null || v < 0 || v > 45 ? [] : [{ name, value: degrees(v, unit), up: press(which, 1), down: press(which, -1), tone }]);
    return { big: degrees(at(day, p.temp, t), unit, 1), rows: [...row('Heat to', low, 0, 'heat'), ...row('Cool to', high, 1, 'cool')], note: turned[key] ? 'Held all day' : 'Simulated', busy: trying };
  };
  const compared = now && room === null && screen === 'building' && model ? Object.entries(pairs).map(([z, p]) => ({ z: Number(z), p, d: p.held ? 0 : gap(p), old: !isNow(Number(z)) })).sort((a, b) => Number(a.old) - Number(b.old) || Math.abs(b.d) - Math.abs(a.d)) : [];
  const assumed = now ? assumedOf(link) : [], basis = !model?.calibration?.pass ? 'not calibrated' : model.calibration.practice ? 'practice bills' : 'monthly electricity only';
  const newest = (lives ? compared.filter((x) => !x.old) : compared).reduce((a, x) => Math.max(a, Date.parse(x.p.at)), 0);
  return (
    <main onDragOver={(e) => { if (e.dataTransfer.types.includes('Files')) { e.preventDefault(); setOver(true); } }} onDragLeave={(e) => { if (e.target === e.currentTarget || !e.relatedTarget) setOver(false); }} onDrop={(e) => { e.preventDefault(); void load(e.dataTransfer.files[0]); }} data-dark={dark || undefined} style={{ background: `radial-gradient(120% 90% at 50% 35%, ${sky(light.height)}, color-mix(in srgb, ${sky(light.height)} 82%, #6d6256))` }}>
      {model && plant && (
        <>
          <Building key={model.id} model={model} day={day} t={t} range={range} unit={unit} picked={room} onPick={pickRoom} roof={roof} readings={readings} says={now && byGap ? gapText : undefined} dial={dial()} list={compared.length > 0} physics={physics} models={now && physical && !byGap && model.zones.length < 9 ? model.zones.map((_, z) => (isNow(z) ? degrees(pairs[z].model, unit) : null)) : null} level={level} active={screen === 'building'} light={light} />
          <System key={`s-${model.id}-${family?.id}`} layout={`${model.id}-${family?.id}`} beside={wide > 1250 ? { right: 420, bottom: 0 } : { right: 0, bottom: wide > 900 ? 24 + 35 * Math.ceil(table.length / 2) : 190 }} onRoom={kinds.length > 1 ? showRoom : undefined} model={model} plant={plant} day={real?.day ?? day} t={real ? 0 : t} real={real} range={range} unit={unit} picked={room} onPick={pickRoom} part={part} onPart={(p) => { setPart(p); setRoom(null); }} active={screen === 'system'} />
        </>
      )}
      {over && <div className="drop">Drop it</div>}
      {bare && !error && <div className="center"><p className="hello">Load the building from the office</p>{opener}</div>}
      {!model && !error && !bare && <div className="center"><span className="dots" /></div>}
      {error && <div className="center"><p>{error}</p><button onClick={() => { setError(''); setAgain(again + 1); }}>Try again</button></div>}

      <header>
        <div className="which">
          <button className="title" aria-expanded={menu} disabled={!list.length} onClick={() => setMenu(!menu)}>{list.find((b) => b.id === id)?.name ?? ''}{list.length > 0 && <svg viewBox="0 0 12 8"><path d="M1 1l5 5 5-5" /></svg>}</button>
          {link && <p className="link" data-state={canLive && !lives ? 'silent' : link.state}><i />{link.state === 'off' ? `Not linked · simulated · ${basis}` : link.state === 'other' ? 'Office has a newer model' : link.state === 'silent' ? 'No readings' : canLive && !lives ? 'No readings' : `${link.state === 'warming' ? 'Warming up' : link.practice ? 'Practice link' : 'Linked'} · ${basis}`}</p>}
          {menu && <div className="menu">{list.map((b) => <button key={b.id} aria-current={b.id === id || undefined} onClick={() => { setId(b.id); setMenu(false); }}>{b.name}</button>)}{opener}</div>}
        </div>
        <nav>{(['building', 'system'] as const).map((s) => <button key={s} aria-pressed={screen === s} onClick={() => setScreen(s)}>{s === 'building' ? 'Building' : 'System'}</button>)}</nav>
        <div className="end">
          <button onClick={() => setUnit(unit === 'F' ? 'C' : 'F')} aria-label="Change between Fahrenheit and Celsius">°{unit}</button>
        </div>
      </header>

      {screen === 'building' && model && (
        <aside>
          {floors.length > 1 && floors.map((f, i) => <button key={f} aria-pressed={level === f} onClick={() => { setLevel(f); setRoom(null); }}>{floors.length - i}</button>)}
          {surfacePoints(model).length > 0 && <button aria-pressed={physical} aria-label="Values from EnergyPlus" title="Values from EnergyPlus" onClick={() => setPhysical(!physical)}><Diamond /></button>}
          <button aria-pressed={roof} aria-label="Roof" onClick={() => setRoof(!roof)}><svg viewBox="0 0 24 24"><path d="M3 12L12 5l9 7M6 11v8h12v-8" /></svg></button>
        </aside>
      )}

      {compared.length > 0 && (
        <section className="card pairs" aria-label="Sensor and model, room by room">
          <div><table><thead><tr><th>{compared.length > 1 ? `${compared.length} rooms` : 'Room'}</th><th>Sensor</th><th>Model</th><th>Diff</th></tr></thead>
            <tbody>{compared.map(({ z, p, d, old }) => <tr key={z} data-old={old || undefined} data-far={(!old && !p.held && link?.state !== 'warming' && Math.abs(d) > LIMIT_C) || undefined} onClick={() => pickRoom(z)}><td>{plain(model!.zones[z].name)}</td><td>{old ? '–' : degrees(p.sensor, unit, 1)}</td><td>{old ? '–' : degrees(p.model, unit, 1)}</td><td><span>{old ? hour(p.at) : p.held ? '–' : gapText(d)}</span></td></tr>)}</tbody></table></div>
          <p>{!lives ? 'Last' : link?.practice ? 'Practice' : 'Live'}, {hour(newest)}{lives > 0 && lives < compared.length ? `. ${compared.length - lives} without a reading` : ''}{lives > 0 && compared.some((x) => !x.old && x.p.held) ? `. ${heldWhy(link)}` : link?.state === 'warming' ? '. Model is warming up' : ''}{assumed.length > 0 && `. Assumed: ${assumed.join(', ')}`}<button aria-pressed={byGap} onClick={() => setByGap(!byGap)}>Color by difference</button></p>
        </section>
      )}
      {!now && Object.keys(turned).length > 0 && <div className="turned">{Object.keys(turned).length === 1 ? 'Thermostat changed' : `${Object.keys(turned).length} thermostats changed`}<button onClick={() => setTurned({})}>Reset</button></div>}

      {screen === 'system' && model && family && (
        <>
          {(kinds.length > 1 || family.items.length > 1) && <div className="kinds">
            {kinds.length > 1 && kinds.map((f) => <button key={f.id} aria-pressed={f === family} onClick={() => { setKind(f.id); pickRoom(null); }}>{f.label}</button>)}
            {family.items.length > 1 && <select value={item?.id} aria-label={`Which ${family.label}`} onChange={(e) => { setWhich({ ...which, [family.id]: e.target.value }); pickRoom(null); }}>{family.items.map((i) => <option key={i.id} value={i.id}>{i.name}</option>)}</select>}
          </div>}
          <Points rows={table} live={now} held={now && Object.keys(pairs).some((z) => isNow(Number(z)) && pairs[Number(z)].held)} from={{ practice: 'Practice', bacnet: 'BACnet', sensor: 'Sensor' }[link?.source ?? 'sensor']} unit={unit} halves={wide > 900 && wide <= 1250} />
        </>
      )}
      {now && sorry && <div className="turned">{sorry}<button onClick={() => setSorry('')}>OK</button></div>}
      {now && !sorry && asked === null && control?.held && !control.silent && <div className="turned">Thermostat held<button onClick={() => setAsked({ to: null, sent: 0 })}>Back to schedule</button></div>}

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

      {screen === 'building' && room === null && physics.length > 0 && <div className="key">{now && <span><i />{sensorName}</span>}<span><Diamond />EnergyPlus</span></div>}

      {model && (
        <footer data-now={now || undefined}>
          {now && <p className="live" data-lost={!lives || undefined}><i />{lives ? 'Now' : 'No readings'}</p>}
          <button className="play" onClick={() => setPlay(!play)} disabled={!day} aria-label={play ? 'Pause' : 'Play the day'}><svg viewBox="0 0 24 24">{play ? <path d="M7 5h4v14H7zM13 5h4v14h-4z" /> : <path d="M8 5l12 7-12 7z" />}</svg></button>
          <div className="time">
            <div className="says"><b>{clock(t)}</b><span>{outside !== null && `${degrees(outside, unit)} outside`}</span></div>
            <input type="range" min={0} max={1439} value={t} aria-label="Time of day" style={{ background: track }} onChange={(e) => { setPlay(false); setT(Number(e.target.value)); }} />
          </div>
          <div className="season">{canLive && <button aria-pressed={now} onClick={() => { setNow(true); setPlay(false); }}>Live</button>}{(['winter', 'summer'] as const).map((s) => <button key={s} aria-pressed={!now && season === s} onClick={() => { setNow(false); setSeason(s); }}>{s === 'winter' ? 'Winter' : 'Summer'}</button>)}</div>
          <div className="scale"><span>{now && byGap ? gapText(range.low) : degrees(range.low, unit)}</span><i style={{ background: `linear-gradient(90deg, ${[0, 0.25, 0.5, 0.75, 1].map((x) => tint(range.low + x * (range.high - range.low), range)).join(',')})` }} /><span>{now && byGap ? gapText(range.high) : degrees(range.high, unit)}</span></div>
        </footer>
      )}
      {wait !== null && model && <div className="busy" role="status"><i style={{ width: `${Math.max(3, wait)}%` }} /><span>Simulating a {season} day</span></div>}
    </main>
  );
}
