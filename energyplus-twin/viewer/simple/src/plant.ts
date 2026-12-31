import type { Reading } from './link';
import { at, type Day, first, type Link, type Model, type Network, type Part, slug } from './data';

/** The one drawing of air and water: pipes, splitters and mixers become lines, and all rooms of an air system become one box. */
export type Kind = 'outdoor' | 'mixbox' | 'fan' | 'cool' | 'heat' | 'chiller' | 'boiler' | 'tower' | 'pump' | 'rooms' | 'other';
export interface Node { id: string; kind: Kind; label: string; name: string; x: number; y: number; w: number; h: number; zones?: number[]; main?: string; extra: [string, string | undefined, 'temp' | 'power' | 'flow'][] }
export interface Edge { id: string; from: string; to: string; medium: 'air' | 'water'; over?: boolean; temp?: string; flow?: string }
export interface Plant { nodes: Node[]; edges: Edge[]; width: number; height: number }

const HIDDEN = /pipe|splitter|(^|[^r]) ?mixer$|connector|duct|node/;
const ROOM = /terminal|zone|reheat|baseboard|radiator|room/;
const kindOf = (p: Part): Kind => {
  const c = p.category.toLowerCase();
  return c.includes('outdoor air') ? 'mixbox' : c.includes('fan') ? 'fan' : c.includes('cooling coil') ? 'cool' : c.includes('heating coil') ? 'heat' : c.includes('chiller') ? 'chiller'
    : c.includes('boiler') || c.includes('water heater') || c.includes('district heating') ? 'boiler' : c.includes('tower') || c.includes('cooler') ? 'tower' : c.includes('pump') && !c.includes('heat pump') ? 'pump' : 'other';
};
const labelOf = (p: Part, kind: Kind) => ({
  mixbox: 'Fresh air mix', cool: 'Cooling', heat: /supp(?!ly)|backup/i.test(p.name) ? 'Backup heat' : 'Heating', chiller: 'Chiller', boiler: 'Boiler', tower: 'Cooling tower', pump: 'Pump',
  fan: /extract|return|exhaust|relief/i.test(p.name) ? 'Return fan' : 'Supply fan', other: p.category.replace(/^./, (c) => c.toUpperCase()), rooms: 'Rooms', outdoor: 'Outside',
})[kind];
const BOX = 118, TILE = 30;
export const columns = (rooms: number) => (rooms < 2 ? 1 : Math.ceil(Math.sqrt(rooms * 1.5)));

export function plantOf(model: Model, day: Day | null): Plant {
  const nodes = new Map<string, Node>(), edges: Edge[] = [];
  const zoneIndex = new Map(model.zones.map((z, i) => [z.id, i]));
  const add = (id: string, kind: Kind, label: string, name: string, x: number, y: number, more: Partial<Node> = {}) => {
    if (!nodes.has(id)) nodes.set(id, { id, kind, label, name, x, y, w: BOX, h: BOX, extra: [], ...more });
    return nodes.get(id)!;
  };
  const rooms = (id: string, zones: number[], x: number, y: number) => {
    const cols = columns(zones.length), one = zones.length === 1 ? 110 : zones.length < 7 ? 58 : TILE;
    const w = Math.max(150, cols * one + 28), h = Math.ceil(zones.length / cols) * one + 62;
    return add(id, 'rooms', zones.length === 1 ? 'Room' : `${zones.length} rooms`, '', x, y - h / 2 + BOX / 2, { w, h, zones });
  };
  const device = (p: Part, x: number, y: number) => {
    const kind = kindOf(p), s = slug(p.id), house = model.networks.length === 0;
    const main = kind === 'fan' ? first(day, `${s}.power_w`, ...(house ? ['fan_power_w'] : [])) : kind === 'cool' ? first(day, `${s}.total_cooling_w`, `${s}.sensible_cooling_w`, ...(house ? ['cooling_power_w'] : []))
      : kind === 'heat' ? first(day, `${s}.heating_w`, ...(house ? [/supp(?!ly)|backup/i.test(p.name) ? 'backup_heating_w' : 'compressor_heating_w'] : [])) : first(day, `${s}.power_w`, `${s}.cooling_w`, `${s}.heating_w`);
    return add(p.id, kind, labelOf(p, kind), p.name, x, y, {
      main, extra: [['Air in', first(day, `${s}.inlet_temp_c`), 'temp'], ['Air out', first(day, `${s}.outlet_temp_c`), 'temp'], ['Air flow', kind === 'fan' ? first(day, `${s}.flow_kg_s`) : undefined, 'flow']],
    });
  };

  /** Where one goes from a part along the lines, past everything that is not drawn. */
  const walk = (net: Network, keep: (p: Part) => string | null) => {
    const part = new Map(net.parts.map((p) => [p.id, p])), next = new Map<string, Link[]>();
    net.links.forEach((l) => next.set(l.from, [...(next.get(l.from) ?? []), l]));
    const out = new Map<string, Edge>();
    for (const p of net.parts) {
      const from = keep(p);
      if (!from) continue;
      const seen = new Set<string>(), todo = (next.get(p.id) ?? []).map((l) => ({ l, temp: l.points?.temp_c, flow: l.points?.flow_kg_s }));
      while (todo.length) {
        const { l, temp, flow } = todo.pop()!, q = part.get(l.to);
        if (!q || q.bypass || /bypass/i.test(q.name) || seen.has(q.id)) continue;
        seen.add(q.id);
        const to = keep(q);
        if (to) { if (to !== from) out.set(`${from}>${to}`, { id: `${net.id}|${from}>${to}`, from, to, medium: net.medium === 'air' ? 'air' : 'water', temp, flow }); continue; }
        for (const m of next.get(q.id) ?? []) todo.push({ l: m, temp: temp ?? m.points?.temp_c, flow: flow ?? m.points?.flow_kg_s });
      }
    }
    return [...out.values()];
  };

  const roomOf = new Map<string, string>(); // a part inside a room -> the box of the rooms
  let lane = 0, right = 0;
  for (const net of model.networks.filter((n) => n.medium === 'air')) {
    const id = `rooms:${net.id}`, s = slug(net.id);
    const zones = net.parts.filter((p) => zoneIndex.has(p.id)).map((p) => zoneIndex.get(p.id)!);
    net.parts.filter((p) => ROOM.test(p.category.toLowerCase()) && !HIDDEN.test(p.category.toLowerCase())).forEach((p) => roomOf.set(p.id, id));
    const found = walk(net, (p) => roomOf.get(p.id) ?? (HIDDEN.test(p.category.toLowerCase()) && kindOf(p) !== 'mixbox' ? null : p.id));
    const parts = new Map(net.parts.map((p) => [p.id, p])), after = new Map(found.map((e) => [e.from, e.to]));
    const start = net.parts.find((p) => kindOf(p) === 'mixbox')?.id ?? after.get(id) ?? net.parts[0]?.id;
    const row: string[] = [], back: string[] = [];
    for (let at: string | undefined = start; at && at !== id && !row.includes(at); at = after.get(at)) row.push(at);
    for (let at = after.get(id); at && !row.includes(at) && !back.includes(at); at = after.get(at)) back.push(at);
    const y = lane + 230, gap = 210, x0 = 230;
    row.forEach((p, i) => device(parts.get(p)!, x0 + i * gap, y));
    const box = rooms(id, zones, x0 + row.length * gap + 20, y);
    if (box.y < lane + 20) { const down = lane + 20 - box.y; row.forEach((p) => { nodes.get(p)!.y += down; }); box.y += down; }
    const top = Math.min(box.y - 20, y - 180);
    back.forEach((p, i) => device(parts.get(p)!, x0 + (row.length - 1 - i) * gap - 40, Math.max(lane + 10, top)));
    const mix = row.find((p) => nodes.get(p)?.kind === 'mixbox');
    if (mix) {
      add(`outdoor:${net.id}`, 'outdoor', 'Outside', '', 0, nodes.get(mix)!.y, { main: 'site.outdoor_temp_c' });
      edges.push({ id: `out:${net.id}`, from: `outdoor:${net.id}`, to: mix, medium: 'air', temp: 'site.outdoor_temp_c', flow: first(day, `${s}.outdoor_air_kg_s`) });
    }
    const early = new Set([id, ...back]), late = new Set<string>(); // the return air, and what comes after the last coil
    let coil = -1;
    row.forEach((p, i) => { if (['cool', 'heat'].includes(nodes.get(p)!.kind)) coil = i; });
    row.slice(Math.max(0, coil)).forEach((p) => late.add(p));
    found.forEach((e) => edges.push({ ...e, temp: first(day, e.temp ?? '') ?? (early.has(e.from) ? first(day, `${s}.return_temp_c`) : late.has(e.from) ? first(day, `${s}.supply_temp_c`) : undefined),
      flow: first(day, e.flow ?? '') ?? first(day, early.has(e.from) ? `${s}.return_flow_kg_s` : `${s}.supply_flow_kg_s`) }));
    right = Math.max(right, box.x + box.w);
    lane = Math.max(box.y + box.h, nodes.get(row[0])?.y ?? 0) + 330;
  }

  // Water hangs below what it serves: first the loops that touch what is there already.
  const wait = model.networks.filter((n) => n.medium !== 'air');
  while (wait.length) {
    const known = (p: Part) => roomOf.get(p.id) ?? (nodes.has(p.id) ? p.id : null);
    const i = Math.max(0, wait.findIndex((n) => n.parts.some((p) => known(p) && kindOf(p) !== 'pump'))), net = wait.splice(i, 1)[0], s = slug(net.id);
    const touch = [...new Set(net.parts.map(known).filter(Boolean))].map((k) => nodes.get(k!)!);
    const fresh = net.parts.filter((p) => !known(p) && !HIDDEN.test(p.category.toLowerCase()));
    const cx = touch.length ? touch.reduce((a, n) => a + n.x + n.w / 2, 0) / touch.length : right / 2, bottom = touch.length ? Math.max(...touch.map((n) => n.y + n.h)) : lane;
    const pumps = fresh.filter((p) => kindOf(p) === 'pump'), rest = fresh.filter((p) => kindOf(p) !== 'pump');
    const spread = (list: Part[], y: number, off: number) => list.forEach((p, k) => {
      const n = device(p, cx - BOX / 2 + off + (k - (list.length - 1) / 2) * 150, y);
      while ([...nodes.values()].some((o) => o !== n && Math.abs(o.x - n.x) < 128 && Math.abs(o.y - n.y) < 128)) n.x += 30;
      const now = n.kind === 'chiller' ? 'supply' : n.kind === 'boiler' ? 'supply' : null;
      if (now && !n.main) n.extra = [['Water out', first(day, `${s}.supply_temp_c`), 'temp'], ['Water back', first(day, `${s}.return_temp_c`), 'temp'], ['Water flow', first(day, `${s}.supply_flow_kg_s`), 'flow']];
      if (n.kind === 'pump') { n.main = first(day, `${s}.supply_flow_kg_s`); n.extra = []; }
    });
    spread(rest, bottom + 210, 0);
    spread(pumps, bottom + 64, 104);
    const makes = new Set(rest.map((p) => p.id));
    walk(net, (p) => known(p) ?? (HIDDEN.test(p.category.toLowerCase()) ? null : p.id)).forEach((e) => edges.push({ ...e, temp: first(day, makes.has(e.from) ? `${s}.supply_temp_c` : `${s}.return_temp_c`), flow: first(day, `${s}.supply_flow_kg_s`) }));
  }

  if (!model.networks.length) { // one unit in the room, as in the small house
    const rank: Kind[] = ['mixbox', 'fan', 'cool', 'heat'], order = [...model.alone].filter((p) => rank.includes(kindOf(p))).sort((a, b) => rank.indexOf(kindOf(a)) - rank.indexOf(kindOf(b)) || Number(/supp(?!ly)|backup/i.test(a.name)) - Number(/supp(?!ly)|backup/i.test(b.name)));
    order.forEach((p, i) => device(p, i * 210, 60));
    const box = rooms('rooms:all', model.zones.map((_, i) => i), order.length * 210 + 10, 60);
    box.y = 60; // the return air goes over the top
    const chain = [box.id, ...order.map((p) => p.id), box.id], supply = first(day, 'supply_air_temp_c'), room = first(day, 'zone_temp_c');
    if (order.length) chain.slice(1).forEach((to, i) => edges.push({ id: `unit:${i}`, from: chain[i], to, medium: 'air', over: i === 0, temp: i === chain.length - 2 ? supply : i < 2 ? room : undefined, flow: first(day, 'supply_air_flow_kg_s') }));
  }
  const all = [...nodes.values()], x0 = Math.min(...all.map((n) => n.x)), y0 = Math.min(...all.map((n) => n.y));
  all.forEach((n) => { n.x -= x0; n.y -= y0; });
  return { nodes: all, edges, width: Math.max(...all.map((n) => n.x + n.w)), height: Math.max(...all.map((n) => n.y + n.h)) };
}

/** Whether a part does something now. Null when the model gives no value for it. */
export function works(node: Node, edges: Edge[], day: Day | null, t: number): boolean | null {
  const flows = edges.filter((e) => e.from === node.id || e.to === node.id).map((e) => at(day, e.flow, t)).filter((v): v is number => v !== null);
  if (node.kind === 'chiller' || node.kind === 'boiler') {
    const out = edges.find((e) => e.from === node.id), back = edges.find((e) => e.to === node.id), a = at(day, out?.temp, t), b = at(day, back?.temp, t);
    return a === null || b === null || !flows.length ? null : Math.max(...flows) > 0.01 && Math.abs(a - b) > 0.2;
  }
  if (node.main && node.kind !== 'outdoor') return (at(day, node.main, t) ?? 0) > (node.kind === 'pump' ? 0.01 : 1);
  return flows.length ? Math.max(...flows) > 0.001 : null;
}

/** What the building itself says about the drawing. What nobody measures stays empty: no simulated value stands in for it. */
export interface Real { day: Day; parts: Record<string, { on: boolean | null; says: string; temp: Reading | null; supply: Reading | null }>; moves: (e: Edge) => boolean }
export const FRESH_S = 300; // an older relay or valve is not shown as its state now
export function realOf(plant: Plant, readings: Reading[]): Real {
  const byPoint = new Map(readings.map((r) => [r.point, r])), byTwin = new Map(readings.filter((r) => r.kind === 'observation' && r.twin).map((r) => [r.twin!, r])), series: Day['series'] = {};
  byTwin.forEach((r, twin) => { for (const n of twin === 'weather.dry_bulb_c' ? ['site.outdoor_temp_c', 'outdoor_temp_c'] : [twin]) series[n] = [r.value]; });
  const fresh = (name: string) => { const r = byPoint.get(name); return r && r.age_s <= FRESH_S ? r.value : null; };
  const parts: Real['parts'] = {};
  for (const n of plant.nodes) {
    const s = slug(n.id), valve = fresh(`valve:${s}`), relay = n.kind === 'cool' ? fresh('cool_relay') : n.kind === 'heat' && n.label !== 'Backup heat' ? fresh('heat_relay') : null, state = fresh(`status:${s}`) ?? relay;
    const makes = ['cool', 'heat', 'chiller', 'boiler'].includes(n.kind), leaving = plant.edges.find((e) => e.from === n.id)?.temp;
    parts[n.id] = { on: valve !== null ? valve > 0 : state === null ? null : state > 0, says: valve !== null ? `${Math.round(valve)}%` : state === null ? '' : state > 0 ? 'On' : 'Off',
      temp: makes ? byTwin.get(`${s}.outlet_temp_c`) ?? (relay === null && n.label !== 'Backup heat' ? byTwin.get(leaving ?? '') : null) ?? null : null,
      supply: relay === null ? null : byTwin.get('supply_air_temp_c') ?? null }; // one unit: its coils share the air that leaves it
  }
  const running = new Set<string>(), net = (e: Edge) => (e.id.startsWith('out:') ? e.id.slice(4) : e.id.split(/[|]|:\d+$/)[0]);
  for (const e of plant.edges) for (const id of [e.from, e.to]) {
    const kind = plant.nodes.find((n) => n.id === id)!.kind;
    if (parts[id].on && (e.medium === 'air' ? ['fan', 'cool', 'heat'] : ['pump', 'chiller', 'boiler']).includes(kind)) running.add(net(e));
  }
  return { day: { date: '', step_min: 10, series }, parts, moves: (e) => running.has(net(e)) };
}
