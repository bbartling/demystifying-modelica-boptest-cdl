import type { Control, Reading } from './link';
import { at, type Day, first, plain, roomPoints, type Link, type Model, type Network, type Part, slug } from './data';

/** The one drawing of air and water: pipes, splitters and mixers become lines, and all rooms of an air system become one box. */
export type Kind = 'outdoor' | 'mixbox' | 'fan' | 'cool' | 'heat' | 'chiller' | 'boiler' | 'tower' | 'pump' | 'ahu' | 'damper' | 'rooms' | 'other';
export interface Node { id: string; kind: Kind; label: string; name: string; x: number; y: number; w: number; h: number; zones?: number[]; main?: string; ref?: string; leaves?: string[]; extra: [string, string | undefined, 'temp' | 'power' | 'flow'][] }
export interface Edge { id: string; from: string; to: string; medium: 'air' | 'water'; over?: boolean; flat?: boolean; temp?: string; flow?: string }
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
  fan: /extract|return|exhaust|relief/i.test(p.name) ? 'Return fan' : 'Supply fan', ahu: 'Air handler', damper: 'Damper', other: p.category.replace(/^./, (c) => c.toUpperCase()), rooms: 'Rooms', outdoor: 'Outside',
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
    const boxes = new Set(net.parts.filter(terminal).map((p) => p.id)), inRoom = (p: Part) => ['heat', 'cool', 'fan'].includes(kindOf(p)) && ((zones.length > 1 && p.zones?.length === 1) || net.links.some((l) => l.to === p.id && boxes.has(l.from))); // the reheat coil of a box belongs to its room
    net.parts.filter((p) => (ROOM.test(p.category.toLowerCase()) && !HIDDEN.test(p.category.toLowerCase())) || inRoom(p)).forEach((p) => roomOf.set(p.id, id));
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
    const mine = new Set(model.alone.flatMap((p) => p.zones ?? [])), box = rooms('rooms:all', model.zones.map((_, i) => i).filter((i) => !mine.size || mine.has(model.zones[i].id)), order.length * 210 + 10, 60);
    box.y = 60; // the return air goes over the top
    const chain = [box.id, ...order.map((p) => p.id), box.id], supply = first(day, 'supply_air_temp_c'), room = first(day, 'zone_temp_c');
    if (order.length) chain.slice(1).forEach((to, i) => edges.push({ id: `unit:${i}`, from: chain[i], to, medium: 'air', over: i === 0, temp: i === chain.length - 2 ? supply : i < 2 ? room : undefined, flow: first(day, 'supply_air_flow_kg_s') }));
  }
  const all = [...nodes.values()], x0 = Math.min(...all.map((n) => n.x)), y0 = Math.min(...all.map((n) => n.y));
  all.forEach((n) => { n.x -= x0; n.y -= y0; });
  return { nodes: all, edges: edges.filter((e) => nodes.has(e.from) && nodes.has(e.to)), width: Math.max(...all.map((n) => n.x + n.w)), height: Math.max(...all.map((n) => n.y + n.h)) };
}

/** Whether a part does something now. Null when the model gives no value for it. */
export function works(node: Node, edges: Edge[], day: Day | null, t: number): boolean | null {
  const flows = edges.filter((e) => e.from === node.id || e.to === node.id).map((e) => at(day, e.flow, t)).filter((v): v is number => v !== null);
  if (node.kind === 'chiller' || node.kind === 'boiler') {
    const out = edges.find((e) => e.from === node.id), back = edges.find((e) => e.to === node.id), a = at(day, out?.temp, t), b = at(day, back?.temp, t);
    return a === null || b === null || !flows.length ? null : Math.max(...flows) > 0.01 && Math.abs(a - b) > 0.2;
  }
  if (node.main && !['outdoor', 'ahu'].includes(node.kind)) return (at(day, node.main, t) ?? 0) > (node.kind === 'pump' || node.kind === 'damper' ? 0.01 : 1);
  return flows.length ? Math.max(...flows) > 0.001 : null;
}

/** The kinds of systems in a building. A kind has one drawing, and a list to choose which one of them it shows. */
export interface Item { id: string; name: string; zone: number | null }
export interface Family { id: string; label: string; items: Item[] }
const boxLabel = (type: string) => (/FourPipeInduction/i.test(type) ? 'Induction unit' : /PIU/i.test(type) ? 'Fan box' : /VAV/i.test(type) ? (/:Reheat|HeatAndCool:Reheat/i.test(type) && !/NoReheat/i.test(type) ? 'VAV box with reheat' : 'VAV box') : 'Air terminal');
const terminal = (p: Part) => /terminal/.test(p.category.toLowerCase()) && !p.bypass;
const single = (model: Model, p: Part) => { const z = p.zones?.length === 1 ? model.zones.findIndex((x) => x.id === p.zones![0]) : -1; return z < 0 ? null : z; };
export function families(model: Model): Family[] {
  const out: Family[] = [], air = model.networks.filter((n) => n.medium === 'air'), sort = (items: Item[]) => items.sort((a, b) => a.name.localeCompare(b.name, 'en', { numeric: true }));
  if (air.length) out.push({ id: 'air', label: 'Air handler', items: sort(air.map((n) => ({ id: n.id, name: plain(n.name), zone: null }))) });
  const boxes = new Map<string, Item[]>();
  for (const n of air) for (const p of n.parts.filter(terminal)) {
    const zone = single(model, p), label = boxLabel(p.object ?? '');
    boxes.set(label, [...(boxes.get(label) ?? []), { id: p.id, name: plain(zone === null ? p.name : model.zones[zone].name), zone }]);
  }
  boxes.forEach((items, label) => out.push({ id: `box:${label}`, label, items: sort(items) }));
  const loops = new Map<string, Item[]>();
  for (const n of model.networks.filter((x) => x.medium !== 'air')) loops.set(n.medium, [...(loops.get(n.medium) ?? []), { id: n.id, name: plain(n.name), zone: null }]);
  loops.forEach((items, medium) => out.push({ id: `loop:${medium}`, label: medium.replace(/^./, (c) => c.toUpperCase()), items: sort(items) }));
  const lone = new Map<number, Item>();
  for (const p of model.alone) { const zone = single(model, p); if (zone !== null && ['fan', 'cool', 'heat'].includes(kindOf(p))) lone.set(zone, { id: model.zones[zone].id, name: plain(model.zones[zone].name), zone }); }
  if (lone.size) out.push({ id: 'unit', label: 'Room unit', items: sort([...lone.values()]) });
  return out;
}

/** The one drawing of a kind, for one of its items. */
export function drawingOf(model: Model, day: Day | null, family: Family | null, item: Item | null): Plant {
  if (!family || !item) return plantOf(model, day);
  if (family.id === 'unit') return plantOf({ ...model, networks: [], alone: model.alone.filter((p) => p.zones?.length === 1 && p.zones[0] === item.id) }, day);
  const net = model.networks.find((n) => n.id === item.id || n.parts.some((p) => p.id === item.id && terminal(p)))!;
  if (family.id === 'air') return plantOf({ ...model, networks: [net], alone: [] }, day);
  return family.id.startsWith('loop:') ? loopOf(model, day, net) : boxOf(model, day, net, item);
}
const framed = (nodes: Node[], edges: Edge[]): Plant => {
  const x0 = Math.min(...nodes.map((n) => n.x)), y0 = Math.min(...nodes.map((n) => n.y));
  nodes.forEach((n) => { n.x -= x0; n.y -= y0; });
  return { nodes, edges, width: Math.max(...nodes.map((n) => n.x + n.w)), height: Math.max(...nodes.map((n) => n.y + n.h)) };
};
/** Pumps, then what makes the water, then who uses it, from left to right. */
function loopOf(model: Model, day: Day | null, net: Network): Plant {
  const { nodes, edges } = plantOf({ ...model, networks: [net], alone: [] }, day), rows = new Map<number, number>();
  const column = (n: Node) => (n.kind === 'pump' ? 0 : ['chiller', 'boiler', 'tower'].includes(n.kind) ? 1 : 2), count = (c: number) => nodes.filter((n) => column(n) === c).length;
  for (const n of nodes) { const c = column(n), i = rows.get(c) ?? 0; rows.set(c, i + 1); n.x = c * 260; n.y = (i - (count(c) - 1) / 2) * 150; }
  const at = new Map(nodes.map((n) => [n.id, n]));
  return framed(nodes, edges.map((e) => (at.get(e.to)!.x > at.get(e.from)!.x ? { ...e, flat: true } : { ...e, over: true })));
}
/** A box in the duct of a room. The ids are the same for every box, so a layout made by hand holds for all of them. */
function boxOf(model: Model, day: Day | null, net: Network, item: Item): Plant {
  const s = slug(item.id), loop = slug(net.id), coils = net.parts.filter((p) => kindOf(p) === 'heat' && item.zone !== null && p.zones?.length === 1 && p.zones[0] === model.zones[item.zone].id);
  const box = (id: string, kind: Kind, label: string, x: number, more: Partial<Node>): Node => ({ id, kind, label, name: item.name, x, y: 0, w: BOX, h: BOX, extra: [], ...more });
  const nodes = [box('box:air', 'ahu', 'Air handler', 0, { ref: net.id, main: first(day, `${s}.inlet_temp_c`, `${loop}.supply_temp_c`), leaves: [`${s}.inlet_temp_c`, `${loop}.supply_temp_c`] }),
    box('box:damper', 'damper', 'Damper', 230, { ref: item.id, main: first(day, `${s}.damper_fraction`), extra: [['Air flow', first(day, `${s}.outlet_flow_kg_s`), 'flow']] }),
    ...coils.map((p, i) => box(`box:coil${i}`, 'heat', 'Reheat', 460 + i * 230, { ref: p.id, main: first(day, `${slug(p.id)}.heating_w`), extra: [['Air out', first(day, `${slug(p.id)}.outlet_temp_c`), 'temp']] })),
    ...(item.zone === null ? [] : [box('box:room', 'rooms', 'Room', 460 + coils.length * 230, { w: 150, h: 172, y: -27, zones: [item.zone] })])];
  return framed(nodes, nodes.slice(1).map((n, i) => ({ id: `box|${i}`, from: nodes[i].id, to: n.id, medium: 'air', temp: first(day, ...(i ? [`${s}.outlet_temp_c`] : [`${s}.inlet_temp_c`, `${loop}.supply_temp_c`])), flow: first(day, `${s}.${i ? 'outlet' : 'inlet'}_flow_kg_s`) })));
}

/** What the building itself says about the drawing. What nobody measures stays empty: no simulated value stands in for it. `sim` is EnergyPlus alone for the same minute. `web`: the outdoor temperature when a weather service gave it.
 *  `unlike`: the reading of this point or series is of another time than EnergyPlus, so there is no difference between the two. */
export interface Real { web: Reading | null; unlike: (name: string | undefined) => boolean; day: Day; sim: Day; fresh: (point: string) => number | null; parts: Record<string, { on: boolean | null; says: string; temp: Reading | null; supply: Reading | null }>; moves: (e: Edge) => boolean }
export const FRESH_S = 300; // an older relay or valve is not shown as its state now
const seriesOf = (twin: string) => (twin === 'weather.dry_bulb_c' ? ['site.outdoor_temp_c', 'outdoor_temp_c'] : [twin]);
export function realOf(plant: Plant, readings: Reading[]): Real {
  const series: Day['series'] = {}, simulated: Day['series'] = {}, byTwin = new Map<string, Reading>(), byPoint = new Map(readings.map((r) => [r.point, r])), unlike = new Set(readings.filter((r) => !r.comparable).flatMap((r) => [r.point, ...(r.twin ? seriesOf(r.twin) : [])]));
  for (const r of readings) if (r.kind === 'observation' && r.twin) for (const n of seriesOf(r.twin)) {
    if (r.value !== null) { series[n] = [r.value]; byTwin.set(r.twin, r); }
    if (r.simulated !== null) simulated[n] = [r.simulated];
  }
  const fresh = (name: string) => { const r = byPoint.get(name); return r && r.value !== null && (r.age_s ?? 1e9) <= FRESH_S ? r.value : null; };
  const parts: Real['parts'] = {};
  for (const n of plant.nodes) {
    const s = slug(n.ref ?? n.id), valve = fresh(`valve:${s}`), relay = n.kind === 'cool' ? fresh('cool_relay') : n.kind === 'heat' && n.label !== 'Backup heat' ? fresh('heat_relay') : null, damper = n.kind === 'damper' ? byTwin.get(`${s}.damper_fraction`)?.value ?? null : null;
    const state = fresh(`status:${s}`) ?? relay, share = valve ?? (damper === null ? null : damper * 100);
    const makes = ['cool', 'heat', 'chiller', 'boiler', 'ahu'].includes(n.kind), leaving = plant.edges.find((e) => e.from === n.id)?.temp, names = n.leaves ?? [`${s}.outlet_temp_c`, ...(relay === null && n.label !== 'Backup heat' && leaving ? [leaving] : [])];
    parts[n.id] = { on: share !== null ? share > 0.5 : state === null ? null : state > 0, says: share !== null ? `${Math.round(share)}%` : state === null ? '' : state > 0 ? 'On' : 'Off',
      temp: makes ? names.map((x) => byTwin.get(x)).find(Boolean) ?? null : null,
      supply: relay === null ? null : byTwin.get('supply_air_temp_c') ?? null }; // one unit: its coils share the air that leaves it
  }
  const running = new Set<string>(), net = (e: Edge) => (e.id.startsWith('out:') ? e.id.slice(4) : e.id.split(/[|]|:\d+$/)[0]);
  for (const e of plant.edges) for (const id of [e.from, e.to]) {
    const kind = plant.nodes.find((n) => n.id === id)!.kind;
    if (parts[id].on && (e.medium === 'air' ? ['fan', 'cool', 'heat', 'damper'] : ['pump', 'chiller', 'boiler']).includes(kind)) running.add(net(e));
  }
  return { web: byTwin.get('weather.dry_bulb_c')?.source === 'web' ? byTwin.get('weather.dry_bulb_c')! : null, unlike: (name) => !!name && unlike.has(name), day: { date: '', step_min: 10, series }, sim: { date: '', step_min: 10, series: simulated }, fresh, parts, moves: (e) => running.has(net(e)) };
}

/** Every point of a drawing: what is read from and written to the building, and what EnergyPlus says for the same thing. */
export interface Row { label: string; way: 'read' | 'write' | 'output' | 'web'; // output: what the building commands by itself. web: from a weather service, not measured here
   kind: 'temp' | 'state' | 'percent' | 'air' | 'water' | 'power'; real: number | null; model: number | null; unlike?: boolean; at?: string } // unlike: the two are of different times. at: when a weather service says that its value was so
export function pointsOf(plant: Plant, model: Model, day: Day | null, t: number, real: Real | null, control: Control | null): Row[] {
  const rows: Row[] = [], said = (name: string | undefined) => (real ? at(real.day, name, 0) : null), sim = (name: string | undefined) => (real ? at(real.sim, name, 0) : at(day, name, t));
  const add = (label: string, way: Row['way'], kind: Row['kind'], own: number | null, name: string | undefined, as = (v: number) => v, point = name) => { const m = sim(name); if ((own !== null || name) && !rows.some((r) => r.label === label)) rows.push({ label, way, kind, real: own, model: m === null ? null : as(m), ...(real?.unlike(point) ? { unlike: true } : {}) }); };
  const outdoor = (own: number | null, name: string | undefined) => { add('Outdoor air', real?.web ? 'web' : 'read', 'temp', own, name); const row = rows.find((r) => r.label === 'Outdoor air'); if (row && real?.web?.event) row.at = real.web.event; };
  const running = (v: number) => Number(v > 50), rooms = plant.nodes.filter((n) => n.kind === 'rooms'), one = rooms.length === 1 && rooms[0].zones!.length === 1 ? model.zones[rooms[0].zones![0]] : null;
  if (one) {
    const p = roomPoints(day, one);
    add('Room temperature', 'read', 'temp', said(p.temp), p.temp);
    if (control) rows.push({ label: 'Heat to', way: 'write', kind: 'temp', real: control.heat_c, model: null }, { label: 'Cool to', way: 'write', kind: 'temp', real: control.cool_c, model: null });
  }
  const twice = (kind: Kind) => plant.nodes.filter((n) => n.kind === kind).length > 1;
  for (const n of plant.nodes) {
    const s = slug(n.ref ?? n.id), name = twice(n.kind) ? `${n.label} ${plant.nodes.filter((x) => x.label === n.label).length > 1 ? plain(n.name) : ''}`.trim() : n.label, leaves = [...(n.leaves ?? [`${s}.outlet_temp_c`])].find((x) => (real ? sim(x) !== null || said(x) !== null : day?.series[x]));
    if (n.kind === 'outdoor') outdoor(said(n.main), real ? undefined : n.main);
    if (n.kind === 'ahu') add('Air from the air handler', 'read', 'temp', leaves ? said(leaves) : null, leaves);
    if (n.kind === 'damper') { add('Damper', 'output', 'percent', said(n.main) === null ? null : said(n.main)! * 100, n.main, (v) => v * 100); add('Air flow', 'read', 'air', null, n.extra[0][1]); }
    if (n.kind === 'cool' || n.kind === 'heat') {
      const relay = n.main && ['cooling_power_w', 'compressor_heating_w'].includes(n.main);
      if (relay) { // one relay asks for heat, and EnergyPlus gives it with the compressor or, in the cold, with the backup
        const both = (n.kind === 'cool' ? [sim(n.main)] : [sim(n.main), sim(first(day, 'backup_heating_w'))]).filter((v): v is number => v !== null);
        rows.push({ label: `${n.label} relay`, way: 'write', kind: 'state', real: real?.fresh(n.kind === 'cool' ? 'cool_relay' : 'heat_relay') ?? null, model: both.length ? running(Math.max(...both)) : null, ...(real?.unlike(n.kind === 'cool' ? 'cool_relay' : 'heat_relay') ? { unlike: true } : {}) });
      }
      else if (n.main === 'backup_heating_w') add('Backup heat', 'read', 'state', null, n.main, running);
      else { if (real) add(`${name} valve`, 'output', 'percent', real.fresh(`valve:${s}`), undefined); add(`${name} output`, 'read', 'power', null, n.main); if (leaves) add(`Air after ${n.label.toLowerCase()}`, 'read', 'temp', said(leaves), leaves); }
    }
    if (['fan', 'pump', 'chiller', 'boiler', 'tower'].includes(n.kind)) add(name, 'read', 'state', real?.fresh(`status:${s}`) ?? null, n.main, (v) => Number(v > (n.kind === 'pump' ? 0.01 : 1)), `status:${s}`);
  }
  for (const e of plant.edges) {
    const from = plant.nodes.find((n) => n.id === e.from)!, to = plant.nodes.find((n) => n.id === e.to)!;
    if (e.temp && to.kind === 'rooms' && e.medium === 'air' && !e.over) add(one ? 'Air to the room' : 'Air to the rooms', 'read', 'temp', said(e.temp), e.temp);
    if (e.temp && ['chiller', 'boiler'].includes(from.kind)) add(`Water from ${from.label.toLowerCase()}`, 'read', 'temp', said(e.temp), e.temp);
    if (e.flow && e.medium === 'water') add('Water flow', 'read', 'water', null, e.flow);
  }
  if (real) outdoor(said('site.outdoor_temp_c') ?? said('outdoor_temp_c'), undefined); // a room unit draws no outdoor air, and EnergyPlus follows it all the same
  return rows;
}
