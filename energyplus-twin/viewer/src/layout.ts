/** The HVAC schematic as a plan: which parts, which ducts and pipes, and where. It is worked out from the model, for any system in it, and knows no
 *  values. Both pages draw it with Schematic.tsx. Three layouts cover everything: a loop of ducts, one box in the duct of a room, and a water loop. */
import { type Model, type Network, type Part, plain, slug } from './data';

export type Kind = 'fan' | 'cool' | 'heat' | 'backup' | 'mix' | 'damper' | 'pump' | 'chiller' | 'boiler' | 'tower' | 'other';
type Names = string[]; // the first that has a value is shown
export type Spot = [number, number];
/** power: electricity in W, on above 1. fuel: what it burns, W. gives: heat or cooling that it delivers, W. open: how far a valve is open in EnergyPlus, 0 to 1. flow: kg/s. share: 0 to 1. temp: °C. state: names of what the building reports, on above 0. valve: % open. */
export interface Piece { id: string; kind: Kind; label: string; name: string; x: number; y: number; scale: number; power?: Names; fuel?: Names; gives?: Names; open?: Names; flow?: Names; share?: Names; temp?: Names; state?: Names; valve?: Names; to?: string; side?: boolean }
export interface Run { id: string; medium: 'air' | 'water'; points: Spot[]; wide: number; temp: Names; flow: Names }
export interface Plate { label: string; names: Names; x: number; y: number; at: Spot | null }
export interface RoomBox { zone: number; x: number; y: number; w: number; h: number; house: boolean }
export interface Drawing {
  w: number; h: number; cabinets: { x: number; y: number; w: number; h: number; label: string; title?: number }[]; runs: Run[]; pieces: Piece[]; plates: Plate[]; rooms: RoomBox[];
  tiles: { zones: number[]; x: number; y: number; w: number; h: number; cols: number; cell: Spot; named: boolean } | null; notes: { text: string; x: number; y: number }[];
}
/** A kind of system in the building, and everything of that kind to choose from. */
export interface Item { id: string; name: string; zone: number | null }
export interface Family { id: string; label: string; items: Item[] }

const HIDDEN = /pipe|splitter|(^|[^r]) ?mixer$|connector|duct|node/;
const BACKUP = /supp(?!ly)|backup/i, OUTDOOR = ['site.outdoor_temp_c', 'outdoor_temp_c'];
const kindOf = (p: Part): Kind => {
  const c = p.category.toLowerCase();
  return c.includes('outdoor air') ? 'mix' : c.includes('terminal') ? 'damper' : c.includes('fan') ? 'fan' : c.includes('cooling coil') || c === 'evaporative cooler' ? 'cool' : c.includes('heating coil') ? (BACKUP.test(p.name) || /electric|resistance/i.test(p.object ?? '') ? 'backup' : 'heat')
    : c.includes('chiller') ? 'chiller' : c.includes('boiler') || c.includes('water heater') || c.includes('district heating') ? 'boiler' : c.includes('tower') || c.includes('cooler') || c.includes('district cooling') ? 'tower' : c.includes('pump') && !c.includes('heat pump') ? 'pump' : 'other';
};
const LABEL: Record<Kind, string> = { fan: 'Fan', cool: 'Cooling', heat: 'Heating', backup: 'Electric heat', mix: 'Mixing', damper: 'Damper', pump: 'Pump', chiller: 'Chiller', boiler: 'Boiler', tower: 'Cooling tower', other: '' };
const isTerminal = (p: Part) => /terminal/.test(p.category.toLowerCase()) && !p.bypass;
const shown = (p: Part) => !p.bypass && !(HIDDEN.test(p.category.toLowerCase()) && kindOf(p) !== 'mix');
const isHouse = (model: Model) => !model.networks.length && model.zones.length === 1; // its points have short names of their own

function piece(p: Part, x: number, y: number, more: Partial<Piece> = {}): Piece {
  const kind = kindOf(p), s = slug(p.id);
  const label = kind === 'backup' && BACKUP.test(p.name) ? 'Backup heat' : kind === 'fan' && /extract|return|exhaust|relief/i.test(p.name) ? 'Return fan' : LABEL[kind] || (p.category === 'zone unit' ? 'Room unit' : p.category.replace(/^./, (c) => c.toUpperCase()));
  return { id: p.id, kind, label, name: plain(p.name), x, y, scale: 1, power: [`${s}.power_w`], fuel: [`${s}.fuel_w`], gives: [`${s}.total_cooling_w`, `${s}.sensible_cooling_w`, `${s}.cooling_w`, `${s}.heating_w`], open: [`${s}.valve_fraction`], state: [`status:${s}`], valve: [`valve:${s}`], ...more };
}
/** The one unit of the small house. */
const OWN: Partial<Record<Kind, Partial<Piece>>> = { fan: { power: ['fan_power_w'], state: ['fan_relay'] }, cool: { power: ['cooling_power_w'], state: ['cool_relay'] }, heat: { power: ['compressor_heating_w'], state: ['heat_relay'] }, backup: { power: ['backup_heating_w'], state: [] } };

/** Which way the air goes through the parts that are drawn. */
function follow(net: Network, from: string, stop: (p: Part) => boolean): Part[] {
  const part = new Map(net.parts.map((p) => [p.id, p])), next = new Map<string, string[]>(), out: Part[] = [], seen = new Set([from]);
  net.links.forEach((l) => next.set(l.from, [...(next.get(l.from) ?? []), l.to]));
  const todo = [...(next.get(from) ?? [])];
  while (todo.length) {
    const p = part.get(todo.shift()!);
    if (!p || seen.has(p.id)) continue;
    seen.add(p.id);
    if (stop(p)) continue;
    if (shown(p)) out.push(p);
    todo.push(...(next.get(p.id) ?? []));
  }
  return out;
}

/** The parts of a network with the air: each one after those that give it air, as far as there is no circle. */
function inOrder(net: Network): Part[] {
  const part = new Map(net.parts.map((p) => [p.id, p])), before = new Map<string, string[]>(), out: Part[] = [], seen = new Set<string>();
  net.links.filter((l) => l.section === 'unit').forEach((l) => before.set(l.to, [...(before.get(l.to) ?? []), l.from]));
  for (const p of net.parts) {
    const todo = [p.id];
    while (todo.length) {
      const id = todo.at(-1)!, first = (before.get(id) ?? []).find((b) => !seen.has(b) && !todo.includes(b));
      if (first) { todo.push(first); continue; }
      todo.pop();
      if (!seen.has(id)) { seen.add(id); if (part.has(id)) out.push(part.get(id)!); }
    }
  }
  return out;
}

const NAMED = 120; // up to this many rooms of one air handler are written out, more of them are coloured squares
const LEFT = 60, TOP = 96, DUCT = 50, CABINET = 252, COL = 132, ROW = 282;

interface Loop { title: string; units: Part[]; back: Part[]; zones: number[]; boxes: Map<number, Part>; fresh: boolean; house: boolean; loop: string | null }
/** The unit on top, supply air down on the right, rooms at the bottom, return air up on the left. */
function ductLoop(model: Model, { title, units, back, zones, boxes, fresh, house, loop }: Loop): Drawing {
  const out: Drawing = { w: 0, h: 0, cabinets: [], runs: [], pieces: [], plates: [], rooms: [], tiles: null, notes: [] };
  const many = zones.length > 1, block = zones.length > 30, named = zones.length <= NAMED, perRow = Math.min(10, zones.length > 10 ? Math.ceil(zones.length / Math.ceil(zones.length / 10)) : zones.length), rows = many && !block ? Math.ceil(zones.length / perRow) : 1;
  const cell: Spot = named ? [116, 56] : [34, 34], cols = Math.max(1, named ? Math.ceil(Math.sqrt(zones.length * 1.3)) : Math.ceil(Math.sqrt(zones.length * 2.6)));
  const gap = 150, inner = Math.max(units.length * gap + 30, many && !block ? perRow * COL : 660, block ? cols * cell[0] + 90 : 0), right = LEFT + inner + 210, mid = TOP + 112;
  const first = LEFT + 105, width = right - LEFT - 210, step = width / Math.max(1, units.length);
  const supply = loop ? [`${loop}.supply_temp_c`] : ['supply_air_temp_c'], returned = loop ? [`${loop}.return_temp_c`] : ['zone_temp_c', ...(zones.length ? [`${slug(model.zones[zones[0]].id)}.temp_c`] : [])];
  const flow = loop ? [`${loop}.supply_flow_kg_s`] : ['supply_air_flow_kg_s', ...units.filter((u) => kindOf(u) === 'fan').map((u) => `${slug(u.id)}.flow_kg_s`)], home = loop ? [`${loop}.return_flow_kg_s`, ...flow] : flow;
  out.cabinets.push({ x: first - 20, y: TOP, w: width + 40, h: CABINET, label: title });
  out.pieces = units.map((u, i) => piece(u, first + step * (i + 0.5), mid, house ? OWN[kindOf(u)] : { to: u.also_in?.find((x) => !x.startsWith('air_loop:')) }));
  const coil = Math.max(...out.pieces.map((p, i) => (['cool', 'heat', 'backup'].includes(p.kind) ? i : -1)), 0), turn = out.pieces[coil]?.x ?? first;
  const run = (id: string, points: Spot[], wide: number, temp: Names, f: Names) => out.runs.push({ id, medium: 'air', points, wide, temp, flow: f });
  const mix = out.pieces.find((p) => p.kind === 'mix');
  if (fresh && mix && loop) { run('fresh', [[mix.x, 26], [mix.x, mid]], DUCT, OUTDOOR, [`${loop}.outdoor_air_kg_s`]); out.cabinets[0].title = mix.x + 48; }
  let low = 0;
  if (!many || block) {
    const y = TOP + CABINET + (back.length ? 180 : 150), cx = (LEFT + right) / 2, w = block ? cols * cell[0] + 40 : 300, h = block ? Math.ceil(zones.length / cols) * cell[1] + 62 : 172;
    run('return', [[cx - w / 2, y], [LEFT, y], [LEFT, mid], [turn, mid]], DUCT, returned, home);
    run('supply', [[turn, mid], [right, mid], [right, y], [cx + w / 2, y]], DUCT, supply, flow);
    if (block) out.tiles = { zones, x: cx - w / 2, y: y - 60, w, h, cols, cell, named };
    else if (zones.length) out.rooms.push({ zone: zones[0], x: cx - w / 2, y: y - 76, w, h, house: true });
    low = Math.max(y + 60, block ? y - 60 + h : y - 76 + h);
  } else {
    const base = TOP + CABINET + 62, x0 = (LEFT + right) / 2 - (perRow * COL) / 2;
    const last = base + (rows - 1) * ROW;
    run('return', [[LEFT, last + 216], [LEFT, mid], [turn, mid]], DUCT, returned, home);
    run('supply', [[turn, mid], [right, mid], [right, last]], DUCT, supply, flow);
    for (let r = 0; r < rows; r++) {
      const mine = zones.slice(r * perRow, (r + 1) * perRow), y = base + r * ROW, at = (i: number) => x0 + COL * (i + 0.5);
      run(`supply-${r}`, [[right, y], [at(0), y]], 36, supply, flow);
      run(`return-${r}`, [[at(mine.length - 1), y + 216], [LEFT, y + 216]], 36, returned, home);
      mine.forEach((z, i) => {
        const box = boxes.get(z), s = box && slug(box.id);
        run(`to-${z}`, [[at(i), y + 30], [at(i), y + 100]], 22, s ? [`${s}.outlet_temp_c`, ...supply] : supply, s ? [`${s}.outlet_flow_kg_s`] : flow);
        run(`from-${z}`, [[at(i), y + 170], [at(i), y + 186]], 22, [`${slug(model.zones[z].id)}.temp_c`, ...returned], s ? [`${s}.outlet_flow_kg_s`] : home);
        if (box && s) out.pieces.push({ id: box.id, kind: 'damper', label: '', name: plain(model.zones[z].name), x: at(i), y: y + 54, scale: 0.8, side: true, share: [`${s}.damper_fraction`], to: box.id });
        out.rooms.push({ zone: z, x: at(i) - 56, y: y + 100, w: 112, h: 70, house: false });
      });
    }
    low = last + 216 + 30;
  }
  back.slice(0, 1).forEach((p) => out.pieces.push(piece(p, LEFT, TOP + CABINET + (many && !block ? 40 : 118), { scale: 0.72, side: true }))); // a fan in the return duct
  out.plates.push({ label: 'Outdoor', names: OUTDOOR, x: fresh && mix ? mix.x + 40 : LEFT - 34, y: 8, at: fresh && mix ? [mix.x, 46] : null },
    { label: 'Return air', names: returned, x: LEFT + 44, y: TOP + CABINET + (many ? -4 : 18), at: [LEFT, TOP + CABINET + (many ? 26 : 48)] }, { label: 'Supply air', names: supply, x: right - 44 - 150, y: TOP + CABINET + (many ? -4 : 18), at: [right, TOP + CABINET + (many ? 26 : 48)] });
  if (many && !block) out.plates.slice(1).forEach((p, i) => { p.y = mid - 30; p.x = i ? right + 40 : LEFT - 190; p.at = [i ? right : LEFT, mid + 60]; });
  out.w = right + (many && !block ? 200 : 44);
  out.h = low + 14;
  if (many && !block) shift(out, 150); // room for the plates on the left
  return out;
}
function shift(d: Drawing, by: number) {
  d.w += by;
  d.cabinets.forEach((c) => { if (c.title) c.title += by; });
  [...d.cabinets, ...d.pieces, ...d.plates, ...d.rooms, ...d.notes, ...(d.tiles ? [d.tiles] : [])].forEach((x) => { x.x += by; });
  d.plates.forEach((p) => { if (p.at) p.at = [p.at[0] + by, p.at[1]]; });
  d.runs.forEach((r) => { r.points = r.points.map(([x, y]) => [x + by, y]); });
}

/** One box in the duct of a room, from the air handler to the room. */
function ductBox(model: Model, net: Network, item: Item): Drawing {
  const box = net.parts.find((p) => p.id === item.id)!, s = slug(box.id), loop = slug(net.id), zone = item.zone === null ? null : model.zones[item.zone].id;
  const inside = net.parts.filter((p) => p.id !== box.id && zone !== null && p.zones?.length === 1 && p.zones[0] === zone && ['heat', 'backup', 'cool', 'fan'].includes(kindOf(p)));
  const parts = [box, ...inside], y = 190, x0 = 330, gap = Math.max(170, (item.name.length * 11.5 + 30) / parts.length), end = x0 + parts.length * gap, room = end + 150;
  const into = [`${s}.inlet_temp_c`, `${loop}.supply_temp_c`], after = [`${s}.outlet_temp_c`, ...inside.map((p) => `${slug(p.id)}.outlet_temp_c`)], flow = [`${s}.outlet_flow_kg_s`, `${s}.inlet_flow_kg_s`];
  const pieces = parts.map((p, i) => piece(p, x0 + gap * (i + 0.5), y, { to: p.also_in?.find((a) => !a.startsWith('air_loop:')), ...(i ? { label: kindOf(p) === 'fan' ? 'Fan' : 'Reheat' } : { scale: 1.4, power: undefined, share: [`${s}.damper_fraction`], flow: [`${s}.outlet_flow_kg_s`] }) }));
  const turn = pieces.at(-1)!.x;
  return {
    w: room + 320, h: 400, tiles: null, cabinets: [{ x: x0 - 10, y: 78, w: end - x0 + 20, h: CABINET, label: item.name }], pieces,
    runs: [{ id: 'in', medium: 'air', points: [[40, y], [turn, y]], wide: DUCT, temp: into, flow }, { id: 'out', medium: 'air', points: [[turn, y], [room, y]], wide: DUCT, temp: after, flow }],
    plates: [{ label: 'Air in', names: into, x: 70, y: 262, at: [200, y] }, { label: 'To the room', names: after, x: end + 4, y: 262, at: [end + 75, y] }],
    rooms: item.zone === null ? [] : [{ zone: item.zone, x: room, y: y - 76, w: 280, h: 172, house: true }], notes: [{ text: `From ${plain(net.name)}`, x: 40, y: 140 }],
  };
}

/** What makes hot or cold water on the left, what uses it on the right, supply on top and return below. */
function waterLoop(net: Network): Drawing {
  const made = new Set(net.links.filter((l) => l.section === 'supply' && l.by !== 'loop').flatMap((l) => [l.from, l.to])), s = slug(net.id), parts = net.parts.filter(shown);
  const pumps = parts.filter((p) => kindOf(p) === 'pump'), makers = parts.filter((p) => kindOf(p) !== 'pump' && made.has(p.id)), users = parts.filter((p) => kindOf(p) !== 'pump' && !made.has(p.id));
  const single = users.filter((p) => p.zones?.length !== 1), some = users.length > 9 && single.length < users.length ? single.slice(0, 8) : users.slice(0, 9), rest = users.length - some.length;
  const supply = [`${s}.supply_temp_c`], back = [`${s}.return_temp_c`], flow = [`${s}.supply_flow_kg_s`], top = 120, low = 480, gap = 168, x0 = 120;
  const before = pumps.filter((p) => net.links.some((l) => l.from === p.id && l.section === 'supply' && l.by !== 'loop')), middle = x0 + Math.max(1, makers.length) * gap + 60;
  const start = x0 + Math.max(0, makers.length - 1) * gap, u0 = middle + 150, count = some.length + (rest ? 1 : 0), last = u0 + Math.max(0, count - 1) * gap;
  const run = (id: string, points: Spot[], temp: Names, f = flow): Run => ({ id, medium: 'water', points, wide: 16, temp, flow: f });
  const makesHot = makers.some((p) => kindOf(p) === 'boiler');
  return {
    w: last + 150, h: low + 90, cabinets: [], tiles: null, rooms: [],
    runs: [...makers.map((p, i) => run(`make-in:${p.id}`, [[x0 + i * gap, low], [x0 + i * gap, 300]], back)), ...makers.map((p, i) => run(`make-out:${p.id}`, [[x0 + i * gap, 300], [x0 + i * gap, top]], supply)),
      run('supply', [[makers.length ? x0 : start, top], [last, top]], supply), run('return', [[last, low], [x0, low]], back),
      ...Array.from({ length: count }, (_, i) => [run(`use-in:${i}`, [[u0 + i * gap, top], [u0 + i * gap, 300]], supply, some[i] ? [`${slug(some[i].id)}.water_flow_kg_s`, ...flow] : flow), run(`use-out:${i}`, [[u0 + i * gap, 300], [u0 + i * gap, low]], back, flow)]).flat()],
    pieces: [...makers.map((p, i) => piece(p, x0 + i * gap, 300, { flow: p.also_in?.length ? [] : flow })), ...some.map((p, i) => piece(p, u0 + i * gap, 300, { to: p.also_in?.[0] })),
      ...(rest ? [{ id: 'rest', kind: makesHot ? 'heat' : 'other', label: `${rest} ${users.every((p) => some.includes(p) || p.zones?.length === 1) ? 'rooms' : 'more'}`, name: '', x: u0 + some.length * gap, y: 300, scale: 1, flow } as Piece] : []),
      ...pumps.slice(0, 2).map((p, i) => piece(p, middle + 6, before.length ? (i ? top : low) : i ? low : top, { power: [`${slug(p.id)}.power_w`], flow, side: true }))],
    plates: [{ label: 'Supply water', names: supply, x: middle - 75, y: 12, at: [middle + 60, top] }, { label: 'Return water', names: back, x: middle - 150, y: low - 130, at: [middle - 75, low] }], notes: [],
  };
}

const boxLabel = (type: string) => (/FourPipeInduction/i.test(type) ? 'Induction unit' : /PIU/i.test(type) ? 'Fan box' : /VAV/i.test(type) ? (/:Reheat|HeatAndCool:Reheat/i.test(type) && !/NoReheat/i.test(type) ? 'VAV box with reheat' : 'VAV box') : 'Air terminal');
const roomOf = (model: Model, p: Part) => { const z = p.zones?.length === 1 ? model.zones.findIndex((x) => x.id === p.zones![0]) : -1; return z < 0 ? null : z; };
/** What stands in one room and hangs on no air system: a packaged unit, a fan coil with its water coils, a radiator. */
const inRoom = (model: Model, zone: number) => [...model.alone, ...model.networks.filter((n) => n.medium !== 'air').flatMap((n) => n.parts.filter((p) => shown(p) && !p.also_in?.some((a) => a.startsWith('air_loop:'))))].filter((p) => roomOf(model, p) === zone && !isTerminal(p));

export function families(model: Model): Family[] {
  const out: Family[] = [], air = model.networks.filter((n) => n.medium === 'air'), sort = (items: Item[]) => items.sort((a, b) => a.name.localeCompare(b.name, 'en', { numeric: true }));
  if (air.length) out.push({ id: 'air', label: 'Air handler', items: sort(air.map((n) => ({ id: n.id, name: plain(n.name), zone: null }))) });
  const boxes = new Map<string, Item[]>();
  for (const n of air) for (const p of n.parts.filter(isTerminal)) {
    const zone = roomOf(model, p), label = boxLabel(p.object ?? '');
    boxes.set(label, [...(boxes.get(label) ?? []), { id: p.id, name: plain(zone === null ? p.name : model.zones[zone].name), zone }]);
  }
  boxes.forEach((items, label) => out.push({ id: `box:${label}`, label, items: sort(items) }));
  const units = model.zones.flatMap((z, i) => (inRoom(model, i).length ? [{ id: z.id, name: plain(z.name), zone: i }] : []));
  if (units.length) out.push({ id: 'unit', label: isHouse(model) ? 'Heat pump' : 'Room unit', items: sort(units) });
  const loops = new Map<string, Item[]>();
  for (const n of model.networks.filter((x) => x.medium !== 'air')) loops.set(n.medium, [...(loops.get(n.medium) ?? []), { id: n.id, name: plain(n.name), zone: null }]);
  loops.forEach((items, medium) => out.push({ id: `loop:${medium}`, label: medium.replace(/^./, (c) => c.toUpperCase()), items: sort(items) }));
  return out;
}
/** The system that a part, a room or a network is drawn in. */
export function placeOf(list: Family[], id: string): { family: Family; item: Item } | null {
  for (const family of list) { const item = family.items.find((i) => i.id === id); if (item) return { family, item }; }
  return null;
}

export function drawingOf(model: Model, family: Family, item: Item): Drawing {
  if (family.id === 'unit') {
    const rank: Kind[] = ['mix', 'fan', 'cool', 'heat', 'backup', 'other'], house = isHouse(model), by = (p: Part) => rank.indexOf(kindOf(p));
    const units = inRoom(model, item.zone!).filter((p) => by(p) >= 0 && kindOf(p) !== 'mix' && (p.whole || !/thermostat|air loop|heat pump$|unit/.test(p.category.toLowerCase()))).sort((a, b) => by(a) - by(b));
    return ductLoop(model, { title: house ? 'Heat pump' : item.name, units, back: [], zones: [item.zone!], boxes: new Map(), fresh: false, house, loop: null });
  }
  const net = model.networks.find((n) => n.id === item.id || n.parts.some((p) => p.id === item.id && isTerminal(p)))!;
  if (family.id.startsWith('loop:')) return waterLoop(net);
  if (family.id.startsWith('box:')) return ductBox(model, net, item);
  const index = new Map(model.zones.map((z, i) => [z.id, i])), zones = net.parts.filter((p) => index.has(p.id)).map((p) => index.get(p.id)!).sort((a, b) => plain(model.zones[a].name).localeCompare(plain(model.zones[b].name), 'en', { numeric: true }));
  const boxes = new Map(net.parts.filter(isTerminal).flatMap((p) => { const z = roomOf(model, p); return z === null ? [] : [[z, p] as const]; }));
  const room = (p: Part) => index.has(p.id) || isTerminal(p), start = net.parts.find((p) => kindOf(p) === 'mix');
  const back = zones.length ? follow(net, model.zones[zones[0]].id, (p) => room(p) || kindOf(p) === 'mix') : [];
  const units = start ? [start, ...follow(net, start.id, room).filter((p) => p.id !== start.id)] : back;
  const placed = new Set([...units, ...(start ? back : [])]), beside = inOrder(net).filter((p) => shown(p) && !room(p) && !placed.has(p)); // before the mixing box, or without one
  const own = [...beside, ...units].filter((p) => !(zones.length > 1 && p.zones?.length === 1));
  return ductLoop(model, { title: item.name, units: own, back: start ? back : [], zones, boxes, fresh: !!start, house: false, loop: slug(net.id) });
}

/** Equipment of the model that no drawing shows. The page names it, so that nobody takes the drawing for all that there is. */
export function undrawn(model: Model): string[] {
  const list = families(model).filter((f) => !f.id.startsWith('box:')), got = new Set(list.flatMap((f) => f.items.flatMap((i) => drawingOf(model, f, i).pieces.map((p) => p.id))));
  const boxed = new Set(model.networks.flatMap((n) => n.parts.filter(isTerminal).map((p) => roomOf(model, p)))); // what stands in the duct of a room is in the drawing of its box
  const parts = [...model.networks.flatMap((n) => n.parts.map((p) => ({ p, water: n.medium !== 'air' }))), ...model.alone.filter((p) => p.whole !== false && kindOf(p) !== 'mix').map((p) => ({ p, water: false }))];
  const lost = parts.filter(({ p, water }) => shown(p) && p.category !== 'zone' && !/plenum/.test(p.category) && !got.has(p.id) && !isTerminal(p) && !(water && (['heat', 'cool', 'backup'].includes(kindOf(p)) || p.zones?.length === 1)) && !(p.zones?.length === 1 && boxed.has(roomOf(model, p)) && kindOf(p) !== 'other'));
  return [...new Set([...lost.map(({ p }) => plain(p.name)), ...(model.not_drawn ?? []).map((p) => plain(p.name))])];
}

/** Where the energy goes: the same few groups for every building. Each group adds up what its parts use. */
export interface Total { label: string; names: Names; fuel: boolean }
export function totalsOf(model: Model): Total[] {
  const groups = new Map<string, Set<string>>(), fuels = new Map<string, Set<string>>(), house = isHouse(model), seen = new Set<string>();
  const add = (to: Map<string, Set<string>>, label: string, name: string) => to.set(label, (to.get(label) ?? new Set()).add(name));
  const take = (p: Part, where: string) => {
    const kind = kindOf(p), s = slug(p.id), label = { pump: 'Pumps', chiller: 'Chiller', boiler: 'Boiler', tower: 'Cooling tower' }[kind as string] ?? where;
    if (seen.has(p.id) || p.bypass || p.category === 'zone' || kind === 'mix' || kind === 'damper') return;
    seen.add(p.id);
    (house ? OWN[kind]?.power ?? [] : [`${s}.power_w`]).forEach((n) => add(groups, label, n));
    if (!house) add(fuels, label, `${s}.fuel_w`);
  };
  for (const n of model.networks) for (const p of n.parts) if (n.medium === 'air' || ['pump', 'chiller', 'boiler', 'tower'].includes(kindOf(p))) take(p, p.zones?.length === 1 && model.zones.length > 1 ? 'Room units' : 'Air handlers');
  model.alone.forEach((p) => take(p, house ? 'Heat pump' : 'Room units'));
  const list = (from: Map<string, Set<string>>, fuel: boolean) => [...from].map(([label, names]) => ({ label, names: [...names], fuel }));
  return [...list(groups, false), ...list(fuels, true)];
}
export const WHOLE: Names = ['building.power_w', 'building_power_w'];

/** Everything that the drawing names, for the list under it. */
export interface Row { label: string; kind: 'temp' | 'state' | 'percent' | 'power' | 'air' | 'water'; names: Names; state?: Names; valve?: Names }
export function rowsOf(model: Model, d: Drawing): Row[] {
  const rows: Row[] = d.plates.map((p) => ({ label: p.label, kind: 'temp', names: p.names })), water = d.runs[0]?.medium === 'water', twice = (p: Piece) => d.pieces.filter((x) => x.label === p.label).length > 1;
  for (const p of d.pieces) {
    const label = p.label ? (twice(p) ? `${p.label}, ${p.name}` : p.label) : `${p.name} damper`;
    if (p.share) rows.push({ label: p.label ? 'Damper' : label, kind: 'percent', names: p.share });
    else if (p.kind !== 'mix' && p.id !== 'rest') rows.push({ label, kind: 'state', names: [...(p.power ?? []), ...(p.gives ?? []), ...(p.fuel ?? [])], state: [...(p.state ?? []), ...(p.valve ?? [])] });
    if (p.kind === 'mix' || p.share || p.id === 'rest') continue;
    if (p.open?.length) rows.push({ label: `${label} valve`, kind: 'percent', names: p.open, valve: p.valve });
    for (const [names, what] of [[p.power, 'electricity'], [p.fuel, 'fuel'], [p.gives, 'output']] as const) if (names?.length) rows.push({ label: `${label} ${what}`, kind: 'power', names });
  }
  const main = d.runs.find((r) => r.id === 'supply' || r.id === 'out');
  if (main) rows.push({ label: water ? 'Water flow' : 'Air flow', kind: water ? 'water' : 'air', names: main.flow });
  for (const r of [...d.rooms.map((x) => x.zone), ...(d.tiles?.zones ?? [])]) rows.push({ label: model.zones.length === 1 ? 'Room' : plain(model.zones[r].name), kind: 'temp', names: roomNames(model, r) });
  return rows;
}
export const roomNames = (model: Model, zone: number) => [`${slug(model.zones[zone].id)}.temp_c`, ...(model.zones.length === 1 ? ['zone_temp_c'] : [])];
