import { useMemo, useState } from 'react';
import { brief, degrees, type Model, mix, plain, power, type Range, tint, inkOn, type Unit } from './data';
import { type Drawing, type Piece, type Plate, type RoomBox, roomNames, type Run, type Spot, totalsOf, WHOLE } from './layout';
import { HEAT, COOL, Symbol } from './symbols';

/** What is known now. sim: EnergyPlus. real: what the building reports, null on a page without one. target: the setpoint of a room, °C. */
export interface Values { sim: (name: string) => number | null; real: ((name: string) => number | null) | null; target: (zone: number) => number | null }
export const pick = (from: ((name: string) => number | null) | null, names: string[] | undefined) => { for (const n of names ?? []) { const v = from?.(n) ?? null; if (v !== null) return v; } return null; };

/** Air and water have a wider span than rooms: blue is cold, orange is warm. */
const flowTint = (c: number | null) => (c === null ? '#b9b6ad' : c < 21 ? mix(COOL, '#c9c6bd', (c - 8) / 13) : mix('#c9c6bd', HEAT, (c - 21) / 17));
export const flowText = (kg: number | null, water: boolean, unit: Unit) => (kg === null ? '–' : water ? (unit === 'F' ? `${Math.round(kg * 15.85)} gpm` : `${kg.toFixed(1)} L/s`) : unit === 'F' ? `${Math.round((kg / 1.204) * 2118.9).toLocaleString('en-US')} cfm` : `${Math.round((kg / 1.204) * 3600).toLocaleString('en-US')} m³/h`);

/** Whether a part runs. The building decides when it says so; without a word of it, EnergyPlus. Null: nobody knows. */
export function runs(p: Pick<Piece, 'power' | 'gives' | 'fuel' | 'flow' | 'share' | 'state' | 'valve'>, v: Values): boolean | null {
  const own = pick(v.real, p.state), valve = pick(v.real, p.valve);
  if (own !== null || valve !== null) return (own ?? valve)! > 0;
  const w = pick(v.sim, [...(p.power ?? []), ...(p.gives ?? []), ...(p.fuel ?? [])]), kg = pick(v.sim, p.flow), share = pick(v.sim, p.share);
  return w !== null ? w > 1 : share !== null ? share > 0.01 : kg !== null ? kg > 0.001 : null;
}
const corner = 26;
function pathOf(points: Spot[]) {
  return points.map(([x, y], i) => {
    const a = points[i - 1], b = points[i + 1];
    if (!a || !b) return `${i ? 'L' : 'M'}${x} ${y}`;
    const r = (p: Spot) => { const d = Math.hypot(p[0] - x, p[1] - y), k = Math.min(corner, d / 2) / (d || 1); return `${x + (p[0] - x) * k} ${y + (p[1] - y) * k}`; };
    return `L${r(a)}Q${x} ${y} ${r(b)}`;
  }).join('');
}
const length = (p: Spot[]) => p.slice(1).reduce((a, q, i) => a + Math.hypot(q[0] - p[i][0], q[1] - p[i][1]), 0);

function Arrows({ run }: { run: Run }) {
  const d = pathOf(run.points), far = length(run.points), k = run.wide / 50, seconds = far / (run.medium === 'air' ? 85 : 60), count = Math.max(1, Math.round(far / (run.wide > 30 ? 62 : 46)));
  return <>{Array.from({ length: count }, (_, i) => (
    <path key={i} d={`M${-8 * k} ${-12 * k}L${6 * k} 0L${-8 * k} ${12 * k}`} className="arrow" strokeWidth={Math.max(2.4, 4.5 * k)}>
      <animateMotion dur={`${seconds.toFixed(2)}s`} begin={`${((-i * seconds) / count).toFixed(2)}s`} repeatCount="indefinite" rotate="auto" path={d} />
    </path>
  ))}</>;
}

/** A value of the building with its green dot, and the one of EnergyPlus with its diamond. */
function Pair({ x, y, real, sim, both, size = 1 }: { x: number; y: number; real: string | null; sim: string | null; both: boolean; size?: number }) {
  if (!both) return <text x={x} y={y} className="val" style={{ fontSize: 21 * size }}>{sim ?? '–'}</text>;
  return (
    <>
      <circle cx={x + 6} cy={y - 7 * size} r="5.5" className="dot" /><text x={x + 19} y={y} className="val" style={{ fontSize: 21 * size }}>{real ?? '–'}</text>
      {sim !== null && <><path d={`M${x + 6} ${y + 9}l6 6-6 6-6-6z`} className="gem" /><text x={x + 19} y={y + 21} className="ep">{sim}</text></>}
    </>
  );
}

function PlateView({ p, v, unit }: { p: Plate; v: Values; unit: Unit }) {
  const both = v.real !== null, t = (x: number | null) => (x === null ? null : degrees(x, unit, 1)), sim = t(pick(v.sim, p.names)), h = both && sim !== null ? 84 : 60;
  return (
    <g>
      {p.at && <><path d={`M${p.x + 75} ${p.y + h / 2}L${p.at[0]} ${p.at[1]}`} className="leader" /><circle cx={p.at[0]} cy={p.at[1]} r="6.5" className="probe" /></>}
      <rect x={p.x} y={p.y} width="150" height={h} rx="14" className="plate" />
      <text x={p.x + 16} y={p.y + 22} className="name">{p.label}</text>
      <Pair x={p.x + 16} y={p.y + 46} real={t(pick(v.real, p.names))} sim={sim} both={both} />
    </g>
  );
}

/** What EnergyPlus says of a part: first what a person looks for, its valve or what it uses, then the heat or cooling that it delivers. */
export function says(p: Piece, v: Values, unit: Unit): [string | null, string | null] {
  const share = pick(v.sim, p.share), w = pick(v.sim, p.power), fuel = pick(v.sim, p.fuel), gives = pick(v.sim, p.gives), open = pick(v.sim, p.open), kg = pick(v.sim, p.flow);
  if (p.share) return [share === null ? null : `${Math.round(share * 100)}%`, null];
  if (p.kind === 'mix') return [null, null];
  const cold = ['cool', 'chiller'].includes(p.kind), out = gives !== null && gives > 1 && !(w !== null && !cold && Math.abs(gives - w) < 0.02 * gives) ? `${power(gives)} ${cold ? 'cooling' : 'heat'}` : null;
  if (open !== null) return [`Valve ${Math.round(open * 100)}%`, out];
  if (w !== null && w > 1) return [`${power(w)} electric`, out];
  if (fuel !== null && fuel > 1) return [`${power(fuel)} fuel`, out];
  if (w !== null || fuel !== null || gives !== null) return out ? [out, null] : ['Off', null];
  return ['pump', 'chiller', 'boiler', 'tower'].includes(p.kind) && kg !== null ? [kg > 0.001 ? flowText(kg, true, unit) : 'Off', null] : [null, null];
}

function PieceView({ p, v, unit, onGo }: { p: Piece; v: Values; unit: Unit; onGo?: (id: string) => void }) {
  const on = runs(p, v), share = pick(v.real, p.share) ?? pick(v.sim, p.share), [sim, more] = says(p, v, unit), valve = pick(v.real, p.valve), state = pick(v.real, p.state);
  const own = valve !== null ? `${Math.round(valve)}%` : state !== null ? (state > 0 ? 'On' : 'Off') : p.share ? (pick(v.real, p.share) === null ? null : `${Math.round(pick(v.real, p.share)! * 100)}%`) : null;
  const go = p.to && onGo ? { onClick: () => onGo(p.to!), role: 'button', tabIndex: 0, className: 'go', onKeyDown: (e: React.KeyboardEvent) => { if (e.key === 'Enter') onGo(p.to!); } } : {};
  const line = (text: string | null, y: number, c: string) => text && <text x={p.x} y={y} textAnchor="middle" className={c}>{text}</text>;
  if (p.side) { // a part in a pipe or a narrow duct: its words stand beside it
    const small = p.kind === 'damper', x = p.x + (small ? 24 : 40);
    return <g {...go}><g transform={`translate(${p.x} ${p.y}) scale(${p.scale})`}><Symbol kind={p.kind} on={on === true} share={share} /></g>{small ? <text x={x} y={p.y + 5} className={own ? 'val small' : 'ep'}>{own ?? sim ?? ''}</text> : <><text x={x} y={p.y - 16} className="name">{p.label}</text>{(own ?? sim) && <text x={x} y={p.y + (p.kind === 'pump' ? 32 : 8)} className={own ? 'val small' : v.real ? 'ep' : 'val small'}>{own ?? (v.real ? `◇ ${sim}` : sim)}</text>}</>}</g>;
  }
  const y = p.y + 50 * Math.max(1, p.scale * 0.8);
  return (
    <g {...go}>
      <g transform={`translate(${p.x} ${p.y}) scale(${p.scale})`}><Symbol kind={p.kind} on={on === true} share={share} /></g>
      <rect x={p.x - 62} y={y + 10} width="124" height={(v.real ? (own ? 62 : 44) : 44) + (more ? 18 : 0)} rx="10" className="cap" />
      {line(p.label, y + 28, 'name mid')}
      {v.real ? <>{own ? line(own, y + 46, 'val small') : null}{sim && line(`◇ ${sim}`, y + (own ? 64 : 48), 'ep')}{more && line(more, y + (own ? 82 : 66), 'ep')}</> : <>{line(sim, y + 47, 'val small')}{line(more, y + 66, 'name')}</>}
    </g>
  );
}

function RoomView({ r, model, v, range, unit, onRoom }: { r: RoomBox; model: Model; v: Values; range: Range; unit: Unit; onRoom: (zone: number) => void }) {
  const names = roomNames(model, r.zone), real = pick(v.real, names), sim = pick(v.sim, names), now = v.real ? real : sim, color = tint(now, range), set = v.target(r.zone), cx = r.x + r.w / 2, both = v.real !== null;
  const act = { onClick: () => onRoom(r.zone), role: 'button', tabIndex: 0, className: 'go', 'aria-label': `${plain(model.zones[r.zone].name)}, thermostat`, onKeyDown: (e: React.KeyboardEvent) => { if (e.key === 'Enter') onRoom(r.zone); } };
  if (r.house) return (
    <g {...act}>
      <path d={`M${r.x} ${r.y + r.h}V${r.y}L${cx} ${r.y - 46}L${r.x + r.w} ${r.y}V${r.y + r.h}Z`} className="house" />
      <path d={`M${r.x + 14} ${r.y + r.h - 14}V${r.y + 8}L${cx} ${r.y - 29}L${r.x + r.w - 14} ${r.y + 8}V${r.y + r.h - 14}Z`} fill={color} opacity="0.5" />
      <text x={cx} y={r.y + 64} textAnchor="middle" className="val" style={{ fontSize: 50 }}>{degrees(now, unit, 1)}</text>
      {both && <text x={cx} y={r.y + 92} textAnchor="middle" className="ep">◇ EnergyPlus {degrees(sim, unit, 1)}</text>}
      {set !== null && <text x={cx} y={r.y + (both ? 124 : 104)} textAnchor="middle" className="name" style={{ fontSize: 18 }}>Set to {degrees(set, unit)}</text>}
    </g>
  );
  const name = plain(model.zones[r.zone].name);
  return (
    <g {...act}>
      <rect x={r.x} y={r.y} width={r.w} height={r.h} rx="12" fill={color} className="room" />
      <text x={cx} y={r.y + 27} textAnchor="middle" style={{ fontSize: 21, fontWeight: 650, fill: inkOn(color) }}>{degrees(now, unit)}{both && sim !== null && <tspan style={{ fontSize: 14, fontWeight: 500 }}> ◇{degrees(sim, unit)}</tspan>}</text>
      <text x={cx} y={r.y + 50} textAnchor="middle" style={{ fontSize: 12.5, fill: inkOn(color) }}>{brief(name, 17)}</text>
      <title>{name}</title>
    </g>
  );
}

/** What the systems use now, one number for each group, and what the whole building uses. */
export function Totals({ model, values: v }: { model: Model; values: Values }) {
  const list = useMemo(() => totalsOf(model), [model]), sum = (names: string[]) => names.reduce<number | null>((a, n) => { const x = v.sim(n); return x === null ? a : (a ?? 0) + x; }, null);
  const rows = list.map((t) => ({ label: t.label, fuel: t.fuel, w: sum(t.names) })).filter((t) => t.w !== null), all = pick(v.sim, WHOLE);
  if (!rows.length) return null;
  return <dl className="totals" aria-label="Energy use now">{rows.map((t) => <div key={t.label + t.fuel}><dt>{t.label}{t.fuel && ', fuel'}</dt><dd>{power(t.w)}</dd></div>)}{all !== null && <div data-all><dt>Whole building, electric</dt><dd>{power(all)}</dd></div>}</dl>;
}

/** The one schematic of both pages. It fits the space it gets; on a narrow screen it is pulled sideways. */
export default function Schematic({ model, drawing: d, values: v, range, unit, onRoom, onGo }: { model: Model; drawing: Drawing; values: Values; range: Range; unit: Unit; onRoom: (zone: number) => void; onGo?: (id: string) => void }) {
  const [hover, setHover] = useState<{ zone: number; x: number; y: number } | null>(null);
  const colored = d.runs.map((r) => ({ r, kg: pick(v.sim, r.flow), d: pathOf(r.points), c: pick(v.real, r.temp) ?? pick(v.sim, r.temp) }));
  const fan = d.pieces.filter((p) => p.kind === 'fan' || p.kind === 'pump').map((p) => runs(p, v)), blown = d.pieces.some((p) => (pick(v.real, p.state) ?? 0) > 0), moving = (kg: number | null) => blown || (kg !== null ? kg > 0.001 : fan.includes(true));
  const now = (z: number) => pick(v.real ?? v.sim, roomNames(model, z));
  return (
    <div className="hvac" style={{ ['--wide' as string]: `${Math.min(1500, d.w * 0.72)}px` }}>
      <svg viewBox={`0 0 ${d.w} ${d.h}`} role="img" aria-label="HVAC schematic">
        {d.cabinets.map((c) => <g key={c.label}><rect x={c.x} y={c.y} width={c.w} height={c.h} rx="22" className="cabinet" /><text x={c.title ?? c.x + 22} y={c.y + 32} className="title-text">{c.label}</text></g>)}
        {colored.map(({ r, d: path }) => <path key={r.id} d={path} className="wall" strokeWidth={r.wide + 6} strokeLinecap={r.medium === 'water' ? 'round' : 'square'} />)}
        {colored.map(({ r, d: path, c, kg }) => <path key={r.id} d={path} className="fluid" stroke={moving(kg) ? flowTint(c) : '#dedad0'} strokeWidth={r.wide} strokeLinecap={r.medium === 'water' ? 'round' : 'square'} />)}
        {colored.filter((x) => moving(x.kg)).map(({ r }) => <Arrows key={r.id} run={r} />)}
        {d.notes.map((n) => <text key={n.text} x={n.x} y={n.y} className="name">{n.text}</text>)}
        {d.plates.filter((p) => pick(v.real, p.names) !== null || pick(v.sim, p.names) !== null).map((p) => <PlateView key={p.label} p={p} v={v} unit={unit} />)}
        {d.pieces.map((p) => <PieceView key={p.id} p={p} v={v} unit={unit} onGo={onGo} />)}
        {d.rooms.map((r) => <RoomView key={r.zone} r={r} model={model} v={v} range={range} unit={unit} onRoom={onRoom} />)}
        {d.tiles && <g><rect x={d.tiles.x} y={d.tiles.y} width={d.tiles.w} height={d.tiles.h} rx="22" className="plate" /><text x={d.tiles.x + 20} y={d.tiles.y + 30} className="name" style={{ fontSize: 17 }}>{d.tiles.zones.length} rooms</text>
          {d.tiles.zones.map((z, i) => {
            const { cell: [w, h], cols, named } = d.tiles!, x = d.tiles!.x + 20 + (i % cols) * w, y = d.tiles!.y + 44 + Math.floor(i / cols) * h, color = tint(now(z), range), name = plain(model.zones[z].name);
            return (
              <g key={z} className="tile" role={named ? 'button' : undefined} tabIndex={named ? 0 : undefined} aria-label={`${name}, thermostat`} onClick={() => onRoom(z)} onKeyDown={(e) => { if (e.key === 'Enter') onRoom(z); }} onPointerMove={(e) => setHover({ zone: z, x: e.clientX, y: e.clientY })} onPointerLeave={() => setHover(null)}>
                <rect x={x + 2} y={y + 2} width={w - 4} height={h - 4} rx={named ? 9 : 6} fill={color} />
                {named && <><text x={x + w / 2} y={y + 24} textAnchor="middle" style={{ fontSize: 18, fontWeight: 650, fill: inkOn(color) }}>{degrees(now(z), unit)}</text><text x={x + w / 2} y={y + 43} textAnchor="middle" style={{ fontSize: 12, fill: inkOn(color) }}>{brief(name, 17)}</text></>}
              </g>
            );
          })}</g>}
      </svg>
      {hover && <div className="tip" style={{ left: hover.x, top: hover.y }}>{plain(model.zones[hover.zone].name)} <b>{degrees(now(hover.zone), unit, 1)}</b></div>}
    </div>
  );
}
