import { useEffect, useMemo, useState } from 'react';
import Building, { Diamond, type Dial } from './Building';
import { degrees, isDark, type Model, ROOMS, sky, slug, step, sun, type Unit } from './data';
import { ago, type Device, devicesOf, heard, hold, type LinkPoint, look, type Seen, setTo, type Site, valuesOf } from './edge';
import { families, placeOf, roomNames } from './layout';
import { pick } from './Schematic';
import { keep, kept, Scale, Tools, Top, topFloor, Wait } from './parts';
import { surfacePoints } from './shape';
import SystemTab from './SystemTab';

interface File { format: string; model: Model; link: { points: LinkPoint[] } }
const TABS = [['3d', '3D'], ['hvac', 'HVAC']] as const, FRESH_MS = 300000;
const part = async <T,>(name: string): Promise<T> => { const r = await fetch(name, { cache: 'no-cache' }); if (!r.ok) throw new Error(`${name} is not in this package`); return r.json(); };

/** The building file of the EnergyPlus app with the values of BACnet in it. Without EnergyPlus everything stays but its own numbers. */
export default function EdgeApp() {
  const [tab, setTab] = useState<'3d' | 'hvac'>(location.hash === '#hvac' ? 'hvac' : '3d'), [unit, setUnit] = useState<Unit>(kept('unit', 'F') === 'C' ? 'C' : 'F');
  const [file, setFile] = useState<File | null>(null), [site, setSite] = useState<Site>({}), [error, setError] = useState(''), [seen, setSeen] = useState<Seen>({ status: null, values: null, hold: null }), [now, setNow] = useState(Date.now());
  const [room, setRoom] = useState<number | null>(null), [roof, setRoof] = useState(false), [plan, setPlan] = useState(false), [level, setLevel] = useState<number | null>(null), [walls, setWalls] = useState(false), [system, setSystem] = useState<string | null>(null), [menu, setMenu] = useState(false), [device, setDevice] = useState<string | null>(null);
  const [asked, setAsked] = useState<{ c: number; sent: boolean; failed: boolean } | null>(null);

  useEffect(() => { keep('unit', unit); }, [unit]);
  useEffect(() => { history.replaceState(null, '', `#${tab}`); }, [tab]);
  useEffect(() => { Promise.all([part<File>('building.json'), part<Site>('site.json')]).then(([f, s]) => { if (f.format !== 'building-package/v2') throw new Error('This building file is of another version'); setFile(f); setSite(s); setLevel(topFloor(f.model)); document.title = `IoT Edge · ${f.model.name}`; }).catch((e) => setError(e.message)); }, []);
  useEffect(() => {
    let alive = true;
    const read = () => look().then((s) => alive && setSeen(s), () => undefined); // what was read before gets old by the clock
    void read();
    const slow = setInterval(() => { if (!document.hidden) void read(); }, 2000), tick = setInterval(() => setNow(Date.now()), 1000);
    return () => { alive = false; clearInterval(slow); clearInterval(tick); };
  }, []);
  const model = file?.model ?? null, { status } = seen, set = setTo(seen, now), target = asked?.c ?? set;
  useEffect(() => { // a press is sent a moment after the last one
    if (!asked || asked.sent || asked.failed) return;
    const timer = setTimeout(() => { setAsked({ ...asked, sent: true }); hold(asked.c).catch(() => setAsked((a) => a && { ...a, failed: true })); }, 400);
    return () => clearTimeout(timer);
  }, [asked]);
  useEffect(() => { // until the thermostat itself says it
    if (asked?.sent && set !== null && Math.abs(set - asked.c) < 0.05) setAsked(null);
  }, [asked, set]);
  useEffect(() => { if (!asked?.failed) return; const timer = setTimeout(() => setAsked(null), 4000); return () => clearTimeout(timer); }, [asked?.failed]);

  const v = useMemo(() => valuesOf(file?.link.points ?? [], seen.values, now), [file, seen, now]), list = useMemo(() => (model ? families(model) : []), [model]), devices = useMemo(() => (model ? devicesOf(site, model.zones, slug) : []), [site, model]);
  const last = heard(seen.values, status), live = last > 0 && now - last < FRESH_MS, working = !!status && now - status.done_at < FRESH_MS, chosen = devices.find((d) => d.id === device) ?? devices[0] ?? null;
  const date = new Date(now), light = sun(`${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`, date.getHours() * 60 + date.getMinutes(), model?.place.latitude ?? 42), dark = tab === '3d' && isDark(light.height);
  const roomOf = (z: number) => ({ real: pick(v.real, roomNames(model!, z)), sim: pick(v.sim, roomNames(model!, z)) });
  const own = (_: number) => model!.zones.length === 1; // the thermostat of the edge device controls one room; the rooms of a larger building are watched
  const dial = (): Dial | null => {
    if (!model || room === null) return null;
    const mine = own(room) && working, call = mine ? (status!.call.heat ? 'heat' : status!.call.cool ? 'cool' : null) : null;
    const press = (by: 1 | -1) => (mine && target !== null ? () => setAsked((a) => ({ c: step(a?.c ?? target, by, unit), sent: false, failed: false })) : undefined);
    return { now: degrees(roomOf(room).real, unit, 1), also: v.twin ? degrees(roomOf(room).sim, unit, 1) : undefined, set: mine && target !== null ? degrees(target, unit) : null, up: press(1), down: press(-1), call, busy: asked && !asked.failed ? (asked.sent ? 70 : 30) : null,
      note: asked?.failed ? 'Not saved, try again' : asked ? 'Saving' : call === 'heat' ? (status!.on.heat ? 'Heating' : 'Wants heat') : call === 'cool' ? (status!.on.cool ? 'Cooling' : 'Wants cooling') : mine ? 'Idle' : own(room) ? 'Not connected' : '' };
  };
  const choose = (d: Device) => { setMenu(false); setDevice(d.id); if (!model || !d.rooms.length) return; const z = d.rooms[0]; if (level !== null) setLevel(model.zones[z].floor); if (tab === '3d') setRoom(z); const to = list.flatMap((f) => f.items.filter((i) => i.zone === z))[0] ?? placeOf(list, model.zones[z].id)?.item; if (to) setSystem(to.id); };
  return (
    <main data-dark={dark || undefined} style={tab === '3d' ? { background: `radial-gradient(120% 90% at 50% 35%, ${sky(light.height)}, color-mix(in srgb, ${sky(light.height)} 82%, #6d6256))` } : undefined}>
      {error ? <div className="center"><p>{error}</p></div> : !model ? <Wait /> : (
        <>
          <Building model={model} temps={model.zones.map((_, z) => roomOf(z).real)} others={model.zones.map((_, z) => roomOf(z).sim)} range={ROOMS} unit={unit} picked={room} onPick={setRoom} roof={roof} plan={plan} level={level} active={tab === '3d'} light={light} dial={dial()}
            physics={walls ? surfacePoints(model).flatMap((s) => { const x = v.sim(s.name); return x === null ? [] : [{ key: s.name, name: s.label, at: s.at, value: degrees(x, unit) }]; }) : []} />
          {tab === '3d' && room === null && <Tools model={model} level={level} onLevel={(l) => { setLevel(l); setRoom(null); }} roof={roof} onRoof={() => setRoof(!roof)} plan={plan} onPlan={() => { setPlan(!plan); setRoof(false); }} physics={v.twin && surfacePoints(model).length ? walls : null} onPhysics={() => setWalls(!walls)} />}
          {tab === 'hvac' && <SystemTab model={model} values={{ sim: v.sim, real: v.real, target: (z) => (own(z) ? target : null) }} range={ROOMS} unit={unit} onRoom={(z) => { setRoom(z); if (level !== null) setLevel(model.zones[z].floor); setTab('3d'); }} source="BACnet" chosen={system} onChoose={setSystem} />}
        </>
      )}
      <Top tabs={TABS} tab={tab} onTab={(x) => { setTab(x); setRoom(null); }} unit={unit} onUnit={() => setUnit(unit === 'F' ? 'C' : 'F')}>
        {chosen && <button className="title" aria-expanded={menu} onClick={() => setMenu(!menu)}>{chosen.name}<svg viewBox="0 0 12 8"><path d="M1 1l5 5 5-5" /></svg></button>}
        {model && <p className="heard" data-live={live || undefined}><i />{live ? `BACnet, ${ago(now - last)}` : 'Not connected'}</p>}
        {menu && <div className="menu">{devices.map((d) => <button key={d.id} aria-current={d === chosen || undefined} onClick={() => choose(d)}>{d.name}</button>)}</div>}
      </Top>
      {room !== null && <div className="pill"><button onClick={() => setRoom(null)}>Back</button></div>}
      {model && <footer className="legend"><span><i />BACnet</span><span data-off={!v.twin || undefined}><Diamond />EnergyPlus{!v.twin && ' off'}</span>{tab === '3d' && <Scale range={ROOMS} unit={unit} />}</footer>}
    </main>
  );
}
