import { lazy, Suspense, useEffect, useMemo, useState } from 'react';
import { json, Refused, type Season, simulatedDay, useToken } from './api';
import Bills from './Bills';
import Building, { type Dial } from './Building';
import { around, at, clock, type Day, dayName, degrees, isDark, middle, type Model, plain, ROOMS, roomPoints, sky, slug, step, sun, type Unit } from './data';
import { placeOf, families } from './layout';
import { keep, kept, Scale, Tools, Top, topFloor, Wait } from './parts';
import { surfacePoints } from './shape';
import SystemTab from './SystemTab';
import ZoneCard from './ZoneCard';

const ModelTab = lazy(() => import('./ModelTab'));
const TABS = [['3d', '3D'], ['hvac', 'HVAC'], ['model', 'Model'], ['bills', 'Guideline 14']] as const;
type Tab = (typeof TABS)[number][0];
const DAY_S = 30; // a day plays in half a minute

function Token({ onDone }: { onDone: () => void }) {
  const [text, setText] = useState('');
  return <form className="center" onSubmit={(e) => { e.preventDefault(); useToken(text); onDone(); }}><p>This server needs its token.</p><input type="password" aria-label="Token" autoFocus value={text} onChange={(e) => setText(e.target.value)} /><button>Open</button></form>;
}

/** EnergyPlus and nothing else: a simulated day in the building and in its systems, what the model is made of, and how well it matches the bills. */
export default function EnergyApp() {
  const [tab, setTab] = useState<Tab>((TABS.find(([t]) => `#${t}` === location.hash) ?? TABS[0])[0]), [unit, setUnit] = useState<Unit>(kept('unit', 'F') === 'C' ? 'C' : 'F'), [season, setSeason] = useState<Season>(kept('season', 'winter') === 'summer' ? 'summer' : 'winter');
  const [model, setModel] = useState<Model | null>(null), [error, setError] = useState(''), [locked, setLocked] = useState(false), [again, setAgain] = useState(0);
  const [base, setBase] = useState<Day | null>(null), [trial, setTrial] = useState<Day | null>(null), [turned, setTurned] = useState<Record<string, [number, number]>>({}), [wait, setWait] = useState<number | null>(null);
  const [t, setT] = useState(540), [play, setPlay] = useState(false), [room, setRoom] = useState<number | null>(null), [roof, setRoof] = useState(false), [plan, setPlan] = useState(false), [level, setLevel] = useState<number | null>(null), [walls, setWalls] = useState(true), [system, setSystem] = useState<string | null>(null), [card, setCard] = useState<number | null>(null);
  const trouble = (e: Error) => { setWait(null); if (e instanceof Refused) setLocked(true); else setError(e.message); };

  useEffect(() => { keep('unit', unit); keep('season', season); }, [unit, season]);
  useEffect(() => { history.replaceState(null, '', `#${tab}`); }, [tab]);
  useEffect(() => { json<Model>('/api/pages/building').then((m) => { setModel(m); setLevel(topFloor(m)); document.title = `EnergyPlus · ${m.name}`; }, trouble); }, [again]);
  useEffect(() => { // the agent may publish another model at any time: the page follows
    const timer = setInterval(() => { if (!document.hidden) json<Model>('/api/pages/building').then((m) => setModel((old) => { if (!old || old.sha256 === m.sha256) return old; setLevel(topFloor(m)); setRoom(null); setCard(null); setTurned({}); setSystem(null); return m; }), () => undefined); }, 60000);
    return () => clearInterval(timer);
  }, []);
  useEffect(() => {
    if (!model) return;
    let alive = true;
    const own = Object.keys(turned).length > 0;
    if (!own) setTrial(null);
    setWait(0);
    const timer = setTimeout(() => simulatedDay<Day>(season, turned, (p) => alive && setWait(p), () => alive).then((d) => { if (!alive || !d) return; (own ? setTrial : setBase)(d); setWait(null); }, (e) => alive && trouble(e)), own ? 900 : 0); // a moment after the last press
    return () => { alive = false; clearTimeout(timer); };
  }, [model, season, turned]);
  useEffect(() => {
    if (!play) return;
    let last = performance.now(), frame = requestAnimationFrame(function go(now) { setT((x) => (x + ((now - last) / 1000) * (1440 / DAY_S)) % 1440); last = now; frame = requestAnimationFrame(go); });
    return () => cancelAnimationFrame(frame);
  }, [play]);

  const day = trial ?? base, list = useMemo(() => (model ? families(model) : []), [model]);
  const light = sun(day?.date ?? '2026-06-21', t, model?.place.latitude ?? 42), dark = tab === '3d' && isDark(light.height);
  const pair = (z: number): [number, number] | null => {
    const zone = model!.zones[z], own = turned[slug(zone.id)], p = roomPoints(day, zone), low = at(day, p.low, t) ?? zone.hold?.[0] ?? null, high = at(day, p.high, t) ?? zone.hold?.[1] ?? null;
    return own ?? (low !== null && high !== null && low > 0 && high < 45 ? [low, high] : null);
  };
  const dial = (): Dial | null => {
    if (!model || room === null) return null;
    const zone = model.zones[room], p = roomPoints(day, zone), now = pair(room), heat = at(day, p.heat, t) ?? 0, cool = at(day, p.cool, t) ?? 0, temp = at(day, p.temp, t);
    const press = (by: 1 | -1) => now ? () => setTurned((all) => { const old = all[slug(zone.id)] ?? now; return { ...all, [slug(zone.id)]: around(step(middle(old), by, unit), Math.max(1, old[1] - old[0])) }; }) : undefined;
    const call = heat > 20 && (!now || temp === null || temp < now[0] + 1) ? 'heat' : cool > 20 ? 'cool' : null; // warm supply air into a room that is warm already is no call for heat
    return { now: degrees(temp, unit, 1), set: now && degrees(middle(now), unit), up: press(1), down: press(-1), call, busy: wait, note: wait !== null ? 'Simulating' : call === 'heat' ? 'Heating' : call === 'cool' ? 'Cooling' : plain(zone.name) };
  };
  const hours = Array.from({ length: 25 }, (_, h) => `${sky(sun(day?.date ?? '2026-06-21', h * 60, model?.place.latitude ?? 42).height)} ${(h / 24) * 100}%`).join(',');
  const showRoom = (z: number) => { setRoom(z); if (level !== null) setLevel(model!.zones[z].floor); setTab('3d'); };
  const openSystem = (z: number) => { const zone = model!.zones[z], own = placeOf(list, zone.id) ?? list.flatMap((f) => f.items.filter((i) => i.zone === z).map((item) => ({ family: f, item })))[0]; if (own) setSystem(own.item.id); setTab('hvac'); };
  const timed = tab === '3d' || tab === 'hvac', outside = at(day, ['site.outdoor_temp_c', 'outdoor_temp_c'].find((n) => day?.series[n]), t);
  return (
    <main data-dark={dark || undefined} style={tab === '3d' ? { background: `radial-gradient(120% 90% at 50% 35%, ${sky(light.height)}, color-mix(in srgb, ${sky(light.height)} 82%, #6d6256))` } : undefined}>
      {locked ? <Token onDone={() => { setLocked(false); setAgain(again + 1); }} /> : error ? <div className="center"><p>{error}</p><button onClick={() => { setError(''); setTurned({}); setAgain(again + 1); }}>Try again</button></div> : !model ? <Wait /> : (
        <>
          <Building model={model} temps={model.zones.map((z) => at(day, roomPoints(day, z).temp, t))} others={null} range={ROOMS} unit={unit} picked={room} onPick={(z) => { setRoom(z); if (card !== null) setCard(z); }} details={card} onDetails={setCard} roof={roof} plan={plan} level={level} active={tab === '3d'} light={light} dial={dial()}
            physics={walls ? surfacePoints(model).flatMap((s) => { const v = at(day, s.name, t); return v === null ? [] : [{ key: s.name, name: s.label, at: s.at, value: degrees(v, unit) }]; }) : []} />
          {tab === '3d' && card !== null && <ZoneCard id={model.zones[card].id} onClose={() => setCard(null)} />}
          {tab === '3d' && room === null && card === null && <Tools model={model} level={level} onLevel={(l) => { setLevel(l); setRoom(null); setCard(null); }} roof={roof} onRoof={() => setRoof(!roof)} plan={plan} onPlan={() => { setPlan(!plan); setRoof(false); }} physics={surfacePoints(model).length ? walls : null} onPhysics={() => setWalls(!walls)} />}
          {tab === 'hvac' && <SystemTab model={model} values={{ sim: (n) => at(day, n, t), real: null, target: (z) => { const p = pair(z); return p && middle(p); } }} range={ROOMS} unit={unit} onRoom={showRoom} source="" chosen={system} onChoose={setSystem} />}
          {tab === 'model' && <Suspense fallback={<Wait />}><ModelTab key={model.sha256} /></Suspense>}
          {tab === 'bills' && <Bills key={model.sha256} sha256={model.sha256} />}
        </>
      )}
      <Top tabs={TABS} tab={tab} onTab={(x) => { setTab(x); setRoom(null); setCard(null); }} unit={unit} onUnit={() => setUnit(unit === 'F' ? 'C' : 'F')}><h1>{model?.name ?? ''}</h1></Top>
      {timed && room !== null && <div className="pill"><button onClick={() => setRoom(null)}>Back</button><button onClick={() => openSystem(room)}>HVAC</button>{tab === '3d' && <button aria-pressed={card !== null} onClick={() => setCard(card === null ? room : null)}>Details</button>}{Object.keys(turned).length > 0 && <button onClick={() => setTurned({})}>Reset setpoints</button>}</div>}
      {timed && room === null && Object.keys(turned).length > 0 && <div className="pill"><button onClick={() => setTurned({})}>Reset setpoints</button></div>}
      {timed && model && !error && !locked && (
        <footer className="clock">
          <button className="play" onClick={() => setPlay(!play)} disabled={!day} aria-label={play ? 'Pause' : 'Play the day'}><svg viewBox="0 0 24 24">{play ? <path d="M7 5h4v14H7zM13 5h4v14h-4z" /> : <path d="M8 5l12 7-12 7z" />}</svg></button>
          <div>
            <p><b>{clock(t)}</b><span>{wait !== null ? `Simulating ${wait}%` : outside !== null ? `${degrees(outside, unit)} outside` : ''}</span></p>
            <input type="range" min={0} max={1439} value={t} aria-label="Time of day" style={{ background: `linear-gradient(90deg, ${hours})` }} onChange={(e) => { setPlay(false); setT(Number(e.target.value)); }} />
          </div>
          <div className="season">{(['winter', 'summer'] as const).map((s) => <button key={s} aria-pressed={season === s} onClick={() => setSeason(s)}>{dayName(model, s)}</button>)}</div>
          <Scale range={ROOMS} unit={unit} />
        </footer>
      )}
    </main>
  );
}
