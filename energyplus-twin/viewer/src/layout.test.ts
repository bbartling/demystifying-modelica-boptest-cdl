/** The schematic is worked out from the model, so these tests are about any model and not about one building. */
import { describe, expect, it } from 'vitest';
import file from '../../examples/house.building.json';
import { brief, dayName, type Link, type Model, type Part } from './data';
import { drawingOf, families, placeOf, rowsOf, totalsOf, undrawn } from './layout';
import { says } from './Schematic';
import { inside } from './shape';

const house = file.model as unknown as Model;

/** A made-up building with one air handler for n rooms, VAV boxes with and without reheat, hot and chilled water. */
function office(n: number): Model {
  const part = (id: string, category: string, object: string, more: Partial<Part> = {}): Part => ({ id, name: id.split(':')[1].replace(/_/g, ' '), category, object, ...more });
  const link = (from: string, to: string): Link => ({ from, to, section: 'made', points: {} }), chain = (...ids: string[]) => ids.slice(1).map((to, i) => link(ids[i], to));
  const zones = Array.from({ length: n }, (_, i) => ({ id: `zone:room_${i + 1}`, name: `Room ${i + 1}`, floor: 0, floor_area_m2: 20 }));
  const box = (i: number) => part(`terminal:box_${i + 1}`, 'air terminal', i % 2 ? 'AirTerminal:SingleDuct:VAV:NoReheat' : 'AirTerminal:SingleDuct:VAV:Reheat', { zones: [zones[i].id] });
  const air = ['mixer:oa', 'cooling_coil:cc', 'heating_coil:hc', 'fan:sf'];
  const parts = [part(air[0], 'outdoor air mixer', 'OutdoorAir:Mixer'), part(air[1], 'cooling coil', 'Coil:Cooling:Water', { also_in: ['plant_loop:chw'] }), part(air[2], 'heating coil', 'Coil:Heating:Water'), part(air[3], 'fan', 'Fan:VariableVolume')];
  return {
    ...house, zones, surfaces: [], windows: [], alone: [],
    networks: [
      { id: 'air_loop:ahu', name: 'AHU 1', medium: 'air', parts: [...parts, ...zones.map((_, i) => box(i)), ...zones.map((z) => part(z.id, 'zone', 'Zone'))], links: [...chain(...air), ...zones.flatMap((z, i) => [...chain(air[3], `terminal:box_${i + 1}`, z.id), link(z.id, air[0])])] },
      { id: 'plant_loop:chw', name: 'CHW', medium: 'chilled water', parts: [part('pump:p', 'pump', 'Pump:VariableSpeed'), part('chiller:c', 'chiller', 'Chiller:Electric:EIR'), part(air[1], 'cooling coil', 'Coil:Cooling:Water')], links: chain('pump:p', 'chiller:c', air[1], 'pump:p') },
    ],
  };
}
const fits = (d: { w: number; h: number }, x: number, y: number) => x >= 0 && y >= 0 && x <= d.w && y <= d.h;
const all = (m: Model) => families(m).flatMap((f) => f.items.map((i) => ({ f, i, d: drawingOf(m, f, i) })));

describe('the schematic', () => {
  it('draws the one heat pump of the house', () => {
    const [{ f, d }, ...rest] = all(house);
    expect([f.label, rest.length]).toEqual(['Heat pump', 0]);
    expect(d.pieces.map((p) => p.label)).toEqual(['Fan', 'Cooling', 'Heating', 'Backup heat']);
    expect(d.rooms.length).toBe(1);
  });
  it('finds each kind of system in a larger building', () => {
    expect(families(office(5)).map((f) => [f.label, f.items.length])).toEqual([['Air handler', 1], ['VAV box with reheat', 3], ['VAV box', 2], ['Chilled water', 1]]);
  });
  it.each([1, 2, 9, 16, 30, 31, 64, 120, 121, 300])('fits on its page with %i rooms, each room once', (n) => {
    const m = office(n);
    for (const { f, d } of all(m)) {
      for (const p of d.pieces) expect(fits(d, p.x, p.y), `${f.label}: ${p.id}`).toBe(true);
      for (const r of d.rooms) expect(fits(d, r.x, r.y) && fits(d, r.x + r.w, r.y + r.h), `${f.label}: room ${r.zone}`).toBe(true);
      for (const r of d.runs) for (const [x, y] of r.points) expect(fits(d, x, y), `${f.label}: ${r.id}`).toBe(true);
    }
    const d = drawingOf(m, families(m)[0], families(m)[0].items[0]), t = d.tiles;
    if (t) { expect(t.named).toBe(n <= 120); expect(fits(d, t.x + t.w, t.y + t.h) && t.x > 110, 'the rooms leave the return duct free').toBe(true); expect(Math.ceil(n / t.cols) * t.cell[1]).toBeLessThanOrEqual(t.h - 44); }
    const rooms = [...d.rooms.map((r) => r.zone), ...(d.tiles?.zones ?? [])].sort((a, b) => a - b);
    expect(rooms).toEqual(m.zones.map((_, i) => i));
    expect(rowsOf(m, d).filter((r) => r.kind === 'temp' && /^Room( |$)/.test(r.label)).length).toBe(n);
  });
  it('a day outside of the usual ones is named by its date', () => {
    const m = { ...house, days: { winter: '2026-10-14', summer: '2026-07-15' } };
    expect([dayName(house, 'winter'), dayName(m, 'winter'), dayName(m, 'summer')]).toEqual(['Winter', 'Oct 14', 'Summer']);
  });
  it('a long name keeps the end that tells rooms apart', () => {
    expect([brief('Atrium', 19), brief('Laboratory Storage B 12', 19), brief('Laboratory Storage C 12', 19)]).toEqual(['Atrium', 'Laboratory…age B 12', 'Laboratory…age C 12']);
  });
  it('the label of an L-shaped room is in the room', () => {
    const l = [0, 0, 0, 10, 0, 0, 10, 1, 0, 1, 1, 0, 1, 10, 0, 0, 10, 0], at = inside([[20, 20, 0, 21, 20, 0, 21, 21, 0, 20, 21, 0], l]), x = at.x, y = -at.z;
    expect((y > 0 && y < 1 && x > 0 && x < 10) || (x > 0 && x < 1 && y > 0 && y < 10)).toBe(true);
  });
  it('a part leads to the system that it belongs to', () => {
    const m = office(3), d = drawingOf(m, families(m)[0], families(m)[0].items[0]);
    expect(placeOf(families(m), d.pieces.find((p) => p.kind === 'cool')!.to!)?.family.label).toBe('Chilled water');
    expect(placeOf(families(m), 'nothing')).toBeNull();
  });
});

describe('electricity, output and valves', () => {
  const at = (now: Record<string, number>) => ({ sim: (n: string) => now[n] ?? null, real: null, target: () => null });
  const pieceOf = (m: Model, family: number, id: string) => { const f = families(m)[family]; return drawingOf(m, f, f.items[0]).pieces.find((p) => p.id === id)!; };
  it('tells what a part uses from what it delivers', () => {
    const m = office(4), now = at({ 'cc.valve_fraction': 0.431, 'cc.total_cooling_w': 72000, 'c.power_w': 41000, 'c.cooling_w': 205000, 'sf.power_w': 4200, 'p.power_w': 0 });
    const water = families(m).findIndex((f) => f.label === 'Chilled water');
    expect(says(pieceOf(m, 0, 'cooling_coil:cc'), now, 'F')).toEqual(['Valve 43%', '72 kW cooling']);
    expect(says(pieceOf(m, 0, 'fan:sf'), now, 'F')).toEqual(['4.2 kW electric', null]);
    expect(says(pieceOf(m, water, 'chiller:c'), now, 'F')).toEqual(['41 kW electric', '205 kW cooling']);
    expect(says(pieceOf(m, water, 'pump:p'), now, 'F')).toEqual(['Off', null]);
    expect(says(pieceOf(m, water, 'chiller:c'), at({}), 'F')).toEqual([null, null]);
  });
  it('adds up each group once, also when a coil is in two systems', () => {
    const t = totalsOf(office(4)), of = (label: string) => t.find((x) => x.label === label && !x.fuel)!.names;
    expect(of('Air handlers')).toEqual(['cc.power_w', 'hc.power_w', 'sf.power_w']);
    expect(of('Pumps')).toEqual(['p.power_w']);
    expect(of('Chiller')).toEqual(['c.power_w']);
    const names = t.filter((x) => !x.fuel).flatMap((x) => x.names);
    expect(new Set(names).size).toBe(names.length);
    expect(totalsOf(house).map((x) => x.label)).toEqual(['Heat pump']);
  });
});

describe('nothing is left out in silence', () => {
  it('draws all of a usual building', () => { expect([undrawn(house), undrawn(office(4)), undrawn(office(40))]).toEqual([[], [], []]); });
  it('draws what stands before the mixing box, and an air handler without one', () => {
    const m = office(3), air = m.networks[0], wheel: Part = { id: 'heat_recovery:wheel', name: 'Wheel', category: 'heat recovery', object: 'HeatExchanger:AirToAir:SensibleAndLatent', zones: [] };
    air.parts.push(wheel);
    air.links.push({ from: wheel.id, to: 'mixer:oa', section: 'unit', points: {} });
    const ids = (x: Model) => { const f = families(x)[0]; return drawingOf(x, f, f.items[0]).pieces.map((p) => p.id); };
    expect(ids(m).slice(0, 2)).toEqual([wheel.id, 'mixer:oa']);
    const without = { ...m, networks: [{ ...air, parts: air.parts.filter((p) => p.id !== 'mixer:oa'), links: air.links.filter((l) => l.from !== 'mixer:oa' && l.to !== 'mixer:oa') }] };
    expect(ids(without)).toEqual(expect.arrayContaining([wheel.id, 'cooling_coil:cc', 'heating_coil:hc', 'fan:sf']));
  });
  it('draws a room unit that has no parts of its own, and names what it can not draw', () => {
    const m = office(2);
    m.alone = [{ id: 'zone_unit:stove', name: 'STOVE', category: 'zone unit', object: 'ZoneHVAC:Baseboard:Convective:Electric', zones: ['zone:room_1'], whole: true }];
    const f = families(m).find((x) => x.label === 'Room unit')!;
    expect(drawingOf(m, f, f.items[0]).pieces.map((p) => p.label)).toEqual(['Room unit']);
    expect(undrawn({ ...m, not_drawn: [{ name: 'TANK', object: 'WaterHeater:Mixed' }] })).toEqual(['Tank']);
    const more = Array.from({ length: 12 }, (_, i): Part => ({ id: `heat_recovery:hx_${i}`, name: `HX ${i}`, category: 'heat exchanger', object: 'HeatExchanger:FluidToFluid' }));
    m.networks[1].parts.push(...more); // more users of the water than the drawing has room for
    expect(undrawn(m)).toHaveLength(5);
  });
});
