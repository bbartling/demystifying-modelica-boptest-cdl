import { useEffect, useMemo, useRef, useState } from 'react';
import { at, type Day, degrees, mix, type Model, plain, power, type Range, roomPoints, tint, type Unit } from './data';
import { columns, type Edge, type Kind, type Node, type Plant, type Real, works } from './plant';

/** Air and water have a wider span than rooms: blue is cold, orange is warm. */
const flowTint = (c: number | null) => (c === null ? '#a9a79f' : c < 21 ? mix('#2f7fc1', '#a9a79f', (c - 6) / 15) : mix('#a9a79f', '#e2622b', (c - 21) / 19));
export const flowText = (kg: number | null, water: boolean, unit: Unit) => (kg === null ? '–' : water ? (unit === 'F' ? `${Math.round(kg * 15.85)} gpm` : `${kg.toFixed(1)} L/s`) : unit === 'F' ? `${Math.round((kg / 1.204) * 2118.9).toLocaleString('en-US')} cfm` : `${Math.round((kg / 1.204) * 3600).toLocaleString('en-US')} m³/h`);

export function Icon({ kind, on }: { kind: Kind; on: boolean | null }) {
  const spin = on ? 'spin' : undefined;
  switch (kind) {
    case 'fan': return <g className={spin}>{[0, 120, 240].map((a) => <path key={a} transform={`rotate(${a})`} d="M0 -3C-9 -8 -8 -21 3 -21C11 -20 9 -8 0 -3Z" />)}<circle r="3.4" /></g>;
    case 'pump': return <><circle r="18" fill="none" strokeWidth="3" stroke="currentColor" /><g className={spin}><path d="M-9 -9L13 0L-9 9Z" /></g></>;
    case 'cool': case 'chiller': return <g fill="none" stroke="currentColor" strokeWidth="3" strokeLinecap="round">{[0, 60, 120].map((a) => <path key={a} transform={`rotate(${a})`} d="M0 -19V19M-5 -15L0 -10L5 -15M-5 15L0 10L5 15" />)}</g>;
    case 'heat': case 'boiler': return <path d="M1 -21C4 -12 14 -8 14 5C14 15 7 20 0 20C-8 20 -14 14 -14 6C-14 0 -11 -4 -8 -7C-7 -2 -5 0 -3 1C-4 -8 -3 -16 1 -21Z" />;
    case 'outdoor': return <><circle r="9" /><g stroke="currentColor" strokeWidth="3" strokeLinecap="round">{[0, 45, 90, 135, 180, 225, 270, 315].map((a) => <path key={a} transform={`rotate(${a})`} d="M0 -15V-20" />)}</g></>;
    case 'mixbox': return <g fill="none" stroke="currentColor" strokeWidth="3.4" strokeLinecap="round" strokeLinejoin="round"><path d="M-19 -11H-9C2 -11 0 0 18 0M-19 11H-9C2 11 0 0 18 0M11 -7L18 0L11 7" /></g>;
    case 'damper': return <g fill="none" stroke="currentColor" strokeWidth="3" strokeLinecap="round"><path d="M-20 -17H20M-20 17H20M-12 -9L-4 9M-4 -9L4 9M4 -9L12 9" /></g>;
    case 'ahu': return <g fill="none" stroke="currentColor" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round"><rect x="-19" y="-13" width="38" height="26" rx="5" /><path d="M-9 0H8M2 -6L8 0L2 6" /></g>;
    case 'tower': return <g fill="none" stroke="currentColor" strokeWidth="3" strokeLinecap="round"><path d="M-14 18L-8 -4H8L14 18ZM-7 -12C-3 -16 3 -8 7 -12M-7 -19C-3 -23 3 -15 7 -19" /></g>;
    default: return <rect x="-15" y="-15" width="30" height="30" rx="7" fill="none" stroke="currentColor" strokeWidth="3" />;
  }
}

type Spot = Record<string, { x: number; y: number }>;
interface Box { x: number; y: number; w: number; h: number }

/** A soft line from one box to the other. It leaves and arrives on the sides that face each other. */
function curve(a: Box, b: Box, water: 'out' | 'back' | null, side: boolean) {
  const ax = a.x + a.w / 2, ay = a.y + a.h / 2, bx = b.x + b.w / 2, by = b.y + b.h / 2, dx = bx - ax, dy = by - ay;
  const gapX = Math.max(b.x - a.x - a.w, a.x - b.x - b.w), gapY = Math.max(b.y - a.y - a.h, a.y - b.y - b.h);
  if (side) { // the return air comes in from above
    const s = Math.sign(dx) || 1, x0 = ax + (s * a.w) / 2;
    return `M${x0} ${ay}C${bx - s * 60} ${ay} ${bx} ${ay} ${bx} ${b.y}`;
  }
  if (gapX >= gapY && !water) {
    const s = Math.sign(dx) || 1, y0 = clampTo(by, a.y, a.h, a.h > 200), y1 = clampTo(ay, b.y, b.h, b.h > 200), x0 = ax + (s * a.w) / 2, x1 = bx - (s * b.w) / 2, k = Math.max(30, Math.abs(x1 - x0) / 2);
    return `M${x0} ${y0}C${x0 + s * k} ${y0} ${x1 - s * k} ${y1} ${x1} ${y1}`;
  }
  const s = Math.sign(dy) || 1, off = water === 'out' ? -26 : 26, y0 = ay + (s * a.h) / 2, y1 = by - (s * b.h) / 2, k = Math.max(30, Math.abs(y1 - y0) / 2);
  const x0 = ax + off, x1 = bx + off;
    return `M${x0} ${y0}C${x0} ${y0 + s * k} ${x1} ${y1 - s * k} ${x1} ${y1}`;
}
const clampTo = (v: number, start: number, len: number, big: boolean) => (big ? Math.min(start + len - 40, Math.max(start + 40, v)) : start + len / 2);

export default function System({ model, plant, day, t, range, unit, picked, onPick, part, onPart, active, real, layout, beside, onRoom }: {
  model: Model; plant: Plant; day: Day | null; t: number; range: Range; unit: Unit; picked: number | null; onPick: (zone: number | null) => void; part: string | null; onPart: (id: string | null) => void; active: boolean; layout: string; beside: { right: number; bottom: number }; onRoom?: (zone: number) => void; real: Real | null; // with it `day` holds what was measured, and nothing else
}) {
  const store = `simple-layout-${layout}`;
  const [spot, setSpot] = useState<Spot>(() => { try { return JSON.parse(localStorage.getItem(store) || '{}'); } catch { return {}; } });
  const [view, setView] = useState<{ x: number; y: number; k: number } | null>(null); // null: everything fits
  const [size, setSize] = useState({ w: 1200, h: 700 });
  const [hover, setHover] = useState<{ zone: number; x: number; y: number } | null>(null);
  const frame = useRef<SVGSVGElement>(null), drag = useRef<{ id: string | null; x: number; y: number; from: { x: number; y: number }; moved: boolean } | null>(null);
  useEffect(() => {
    const watch = new ResizeObserver(([e]) => setSize({ w: e.contentRect.width, h: e.contentRect.height }));
    watch.observe(frame.current!);
    return () => watch.disconnect();
  }, []);
  const box = (n: Node): Box => ({ ...n, ...spot[n.id] });
  const fit = useMemo(() => {
    const top = 130, low = 130 + beside.bottom, wide = size.w - beside.right, k = Math.max(0.55, Math.min(1.35, (wide - 90) / plant.width, (size.h - top - low) / plant.height)); // on a phone it stays readable and is pulled along
    return { k, x: Math.max(20, (wide - plant.width * k) / 2), y: top + (size.h - top - low - plant.height * k) / 2 };
  }, [size, plant, beside.right, beside.bottom]);
  const v = view ?? fit, now = useRef(v);
  now.current = v;
  useEffect(() => {
    const el = frame.current!;
    const wheel = (e: WheelEvent) => {
      e.preventDefault();
      const o = now.current, k = Math.min(3, Math.max(0.15, o.k * Math.exp(-e.deltaY * 0.0012))), r = el.getBoundingClientRect(), px = e.clientX - r.left, py = e.clientY - r.top;
      setView({ k, x: px - ((px - o.x) * k) / o.k, y: py - ((py - o.y) * k) / o.k });
    };
    el.addEventListener('wheel', wheel, { passive: false });
    return () => el.removeEventListener('wheel', wheel);
  }, []);
  const byId = new Map(plant.nodes.map((n) => [n.id, n]));
  const most: Record<string, number> = { air: 0.001, water: 0.001 };
  plant.edges.forEach((e) => { const s = e.flow && day?.series[e.flow]; if (s) most[e.medium] = Math.max(most[e.medium], ...s.map((x) => x ?? 0)); });
  const begin = (e: React.PointerEvent, id: string | null) => {
    if (e.button !== 0) return;
    e.stopPropagation();
    frame.current!.setPointerCapture(e.pointerId);
    const n = id ? box(byId.get(id)!) : v;
    drag.current = { id, x: e.clientX, y: e.clientY, from: { x: n.x, y: n.y }, moved: false };
    setHover(null);
  };
  const move = (e: React.PointerEvent) => {
    const d = drag.current;
    if (!d) return;
    const dx = e.clientX - d.x, dy = e.clientY - d.y;
    if (!d.moved && Math.hypot(dx, dy) < 4) return;
    d.moved = true;
    if (d.id) { const id = d.id; setSpot((s) => ({ ...s, [id]: { x: d.from.x + dx / v.k, y: d.from.y + dy / v.k } })); } else setView({ k: v.k, x: d.from.x + dx, y: d.from.y + dy });
  };
  const end = (e: React.PointerEvent) => {
    const d = drag.current;
    drag.current = null;
    if (!d) return;
    if (d.moved) { if (d.id) localStorage.setItem(store, JSON.stringify(spot)); return; }
    const tile = document.elementsFromPoint(e.clientX, e.clientY).find((x) => x.hasAttribute('data-zone'))?.getAttribute('data-zone');
    if (tile && onRoom) onRoom(Number(tile));
    else if (tile) onPick(picked === Number(tile) ? null : Number(tile));
    else onPart(d.id && byId.get(d.id)!.kind !== 'rooms' && d.id !== part ? d.id : null);
  };
  const moved = view !== null || Object.keys(spot).length > 0;

  const b0 = (e: Edge) => e.medium === 'air' && !e.over && byId.get(e.to)!.kind === 'rooms'; // the air that goes to the rooms
  const line = (e: Edge) => {
    const a = box(byId.get(e.from)!), b = box(byId.get(e.to)!), flow = at(day, e.flow, t), on = real ? real.moves(e) : (flow ?? 0) > 0.001, warm = real && b0(e) ? at(day, e.temp, t) : null, water = e.medium === 'water', color = on ? flowTint(at(day, e.temp, t)) : '#c4c1b8';
    const makes = ['chiller', 'boiler', 'tower'].includes(byId.get(e.from)!.kind), mix = byId.get(e.to)!.kind === 'mixbox' || byId.get(e.to)!.kind === 'other';
    const over = `M${a.x + a.w / 2} ${a.y}C${a.x + a.w / 2} ${Math.min(a.y, b.y) - 130} ${b.x + b.w / 2} ${Math.min(a.y, b.y) - 130} ${b.x + b.w / 2} ${b.y}`;
    const d = e.over ? over : curve(a, b, water && !e.flat ? (makes ? 'out' : 'back') : null, !water && mix && a.y + a.h < b.y), wide = water ? 9 : 17;
    return (
      <g key={e.id} className="pipe">
        <path d={d} stroke={color} strokeWidth={wide} opacity={on ? 1 : 0.55} />
        {on && <path d={d} stroke="#fff" strokeWidth={water ? 2.6 : 4} strokeDasharray={water ? '3 15' : '5 21'} className="run" style={{ animationDuration: `${(1.1 / Math.max(0.12, real ? 0.6 : (flow ?? 0) / most[e.medium])).toFixed(2)}s`, ['--gap' as string]: water ? '-18px' : '-26px' }} />}
        {warm !== null && <text x={(a.x + a.w + b.x) / 2} y={a.y + a.h / 2 - 20} textAnchor="middle" className="duct">{degrees(warm, unit)}</text>}
      </g>
    );
  };
  const node = (n: Node) => {
    const b = box(n), own = real?.parts[n.id], on = own ? own.on : works(n, plant.edges, day, t), main = at(day, n.main, t), grab = { onPointerDown: (e: React.PointerEvent) => begin(e, n.id) };
    if (n.kind === 'rooms') {
      const cols = columns(n.zones!.length), one = n.zones!.length === 1 ? 110 : n.zones!.length < 7 ? 58 : 30, x0 = (n.w - cols * one) / 2;
      const temps = n.zones!.map((z) => at(day, roomPoints(day, model.zones[z]).temp, t)), good = temps.filter((x): x is number => x !== null);
      return (
        <g key={n.id} transform={`translate(${b.x} ${b.y})`} className="box" {...grab}>
          <rect className="card-bg" width={n.w} height={n.h} rx="22" />
          <text x={18} y={31} className="name">{n.label}</text>
          <text x={n.w - 18} y={31} className="big" textAnchor="end">{degrees(good.length ? good.reduce((a, c) => a + c, 0) / good.length : null, unit)}</text>
          {n.zones!.map((z, i) => (
            <rect key={z} data-zone={z} className="tile" data-on={picked === z || undefined} x={x0 + (i % cols) * one + 2} y={46 + Math.floor(i / cols) * one + 2} width={one - 4} height={one - 4} rx={one / 5} fill={tint(temps[i], range)}
              onPointerMove={(e) => { if (!drag.current) setHover({ zone: z, x: e.clientX, y: e.clientY }); }} onPointerLeave={() => setHover(null)} />
          ))}
        </g>
      );
    }
    const text = own && n.kind !== 'outdoor' ? (own.temp ? degrees(own.temp.value, unit) : own.says || (n.kind === 'mixbox' ? '' : '–')) : n.kind === 'outdoor' ? degrees(main, unit) : n.kind === 'pump' ? (on ? flowText(main, true, unit) : 'Off') : n.kind === 'mixbox' ? '' : n.kind === 'ahu' ? degrees(main, unit) : n.kind === 'damper' ? (main === null ? '' : `${Math.round(main * 100)}%`) : on === false ? 'Off' : n.main ? power(main) : n.kind === 'chiller' || n.kind === 'boiler' ? degrees(at(day, plant.edges.find((e) => e.from === n.id)?.temp, t), unit) : '';
    const color = on === false || (own && on === null && n.kind !== 'outdoor') ? '#a9a79f' : { cool: '#2f7fc1', chiller: '#2f7fc1', heat: '#e2622b', boiler: '#e2622b', outdoor: '#e5a02c' }[n.kind as string] ?? '#3d3a35';
    return (
      <g key={n.id} transform={`translate(${b.x} ${b.y})`} className="box" data-on={part === n.id || undefined} {...grab}>
        <rect className="card-bg" width={n.w} height={n.h} rx="22" />
        <g transform={`translate(${n.w / 2} ${text ? 36 : 46})`} fill="currentColor" style={{ color }}><Icon kind={n.kind} on={on} /></g>
        {text && <text x={n.w / 2} y={82} textAnchor="middle" className="big" opacity={on === false || text === '–' ? 0.5 : 1}>{text}</text>}
        <text x={n.w / 2} y={102} textAnchor="middle" className="name">{own?.temp && own.says ? `${n.label} ${own.says}` : n.label}</text>
      </g>
    );
  };
  return (
    <div className="screen system" data-off={!active || undefined}>
      <svg ref={frame} onPointerDown={(e) => begin(e, null)} onPointerMove={move} onPointerUp={end} onPointerCancel={() => { drag.current = null; }}>
        <g transform={`translate(${v.x} ${v.y}) scale(${v.k})`}>{plant.edges.map(line)}{plant.nodes.map(node)}</g>
      </svg>
      {active && moved && <button className="tidy" onClick={() => { setSpot({}); setView(null); localStorage.removeItem(store); }}>Tidy up</button>}
      {active && hover && <div className="tip" style={{ left: hover.x, top: hover.y }}>{plain(model.zones[hover.zone].name)} <b>{degrees(at(day, roomPoints(day, model.zones[hover.zone]).temp, t), unit)}</b></div>}
    </div>
  );
}
