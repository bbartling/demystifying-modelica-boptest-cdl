import { describe, expect, it } from 'vitest';
import type { Day, Model } from './data';
import type { Reading } from './link';
import { drawingOf, type Edge, families, type Kind, type Node, type Plant, pointsOf, realOf } from './plant';
import { apart } from './Points';

const node = (id: string, kind: Kind, label: string = kind): Node => ({ id, kind, label, name: '', x: 0, y: 0, w: 1, h: 1, extra: [] });
const edge = (id: string, from: string, to: string, temp?: string, medium: 'air' | 'water' = 'air'): Edge => ({ id, from, to, medium, temp });
const says = (point: string, value: number, more: Partial<Reading> = {}): Reading => ({ point, kind: 'feedback', twin: null, unit: null, value, age_s: 20, simulated: null, comparable: true, ...more });

describe('the drawing of a real building', () => {
  const house: Plant = { width: 1, height: 1, nodes: [node('f:fan', 'fan'), node('c:coil', 'cool'), node('h:dx', 'heat', 'Heating'), node('h:supp', 'heat', 'Backup heat'), node('rooms:all', 'rooms')],
    edges: [edge('unit:0', 'rooms:all', 'f:fan', 'zone_temp_c'), edge('unit:1', 'f:fan', 'c:coil'), edge('unit:2', 'c:coil', 'h:dx'), edge('unit:3', 'h:dx', 'h:supp'), edge('unit:4', 'h:supp', 'rooms:all', 'supply_air_temp_c')] };
  it('shows the relays as they were read back and nothing else', () => {
    const real = realOf(house, [says('heat_relay', 1), says('cool_relay', 0), says('supply_air_temp', 35, { kind: 'observation', twin: 'supply_air_temp_c', simulated: 34 })]);
    expect([real.parts['h:dx'], real.parts['c:coil']].map((p) => [p.on, p.says])).toEqual([[true, 'On'], [false, 'Off']]);
    expect([real.parts['f:fan'], real.parts['h:supp']].map((p) => [p.on, p.says])).toEqual([[null, ''], [null, '']]);
    expect([real.parts['h:supp'].temp, real.parts['h:dx'].temp]).toEqual([null, null]);
    expect(real.parts['h:dx'].supply).toMatchObject({ value: 35, simulated: 34 });
    expect(real.day.series).toEqual({ supply_air_temp_c: [35] });
    expect(house.edges.every(real.moves)).toBe(true);
  });
  it('shows an old relay as unknown', () => {
    const real = realOf(house, [says('heat_relay', 1, { age_s: 900 })]);
    expect([real.parts['h:dx'].on, real.moves(house.edges[0])]).toEqual([null, false]);
  });
  it('shows valves and leaving temperatures of a bigger system, each loop on its own', () => {
    const plant: Plant = { width: 1, height: 1, nodes: [node('coil:cc', 'cool'), node('coil:hc', 'heat'), node('ch:one', 'chiller'), node('b:one', 'boiler'), node('rooms:a', 'rooms')],
      edges: [edge('air:a|1', 'coil:cc', 'rooms:a', 'a.supply_temp_c'), edge('chw|1', 'ch:one', 'coil:cc', 'chw.supply_temp_c', 'water'), edge('hw|1', 'b:one', 'coil:hc', 'hw.supply_temp_c', 'water')] };
    const real = realOf(plant, [says('valve:cc', 62), says('status:one', 1), says('valve:hc', 0), says('cc.outlet_temp_c', 13, { kind: 'observation', twin: 'cc.outlet_temp_c' })]);
    expect(real.parts['coil:cc']).toMatchObject({ on: true, says: '62%', temp: { value: 13 } });
    expect(real.parts['coil:hc']).toMatchObject({ on: false, says: '0%', temp: null });
    expect(real.moves(plant.edges[0])).toBe(true);
    expect(realOf(plant, [says('valve:cc', 62)]).moves(plant.edges[1])).toBe(false);
  });
});

/** A made building: one air handler, twelve plain boxes, two boxes with reheat, one water system. */
const rooms = Array.from({ length: 14 }, (_, i) => ({ id: `zone:room_${i + 1}`, name: `Room_${i + 1}`, floor: 0, floor_area_m2: 20 }));
const box = (i: number) => ({ id: `terminal:box_${i + 1}`, name: `Box_${i + 1}`, category: 'air terminal', object: i < 12 ? 'AirTerminal:SingleDuct:VAV:NoReheat' : 'AirTerminal:SingleDuct:VAV:Reheat', zones: [rooms[i].id] });
const reheat = (i: number) => ({ id: `heating_coil:rh_${i + 1}`, name: `RH_${i + 1}`, category: 'heating coil', zones: [rooms[i].id] });
const model = { id: 'made', name: 'Made', zones: rooms, surfaces: [], windows: [], shading: [], alone: [], north: 0, place: { latitude: 0, longitude: 0 }, networks: [
  { id: 'air_loop:ahu', name: 'AHU', medium: 'air', links: [], parts: [{ id: 'fan:sf', name: 'SF', category: 'fan' }, ...rooms.map((_, i) => box(i)), reheat(12), reheat(13)] },
  { id: 'plant_loop:hw', name: 'HW', medium: 'hot water', links: [], parts: [{ id: 'pump:p', name: 'P', category: 'pump' }, { id: 'boiler:b', name: 'B', category: 'boiler' }] }] } as unknown as Model;
const day: Day = { date: '', step_min: 10, series: { 'room_2.temp_c': [21], 'box_2.damper_fraction': [0.4], 'box_2.inlet_temp_c': [13], 'box_2.outlet_temp_c': [13], 'box_2.outlet_flow_kg_s': [0.2], 'ahu.supply_temp_c': [13], 'room_13.temp_c': [21], 'rh_13.heating_w': [500], 'rh_13.outlet_temp_c': [30] } };
const seen = (twin: string, value: number | null, simulated: number | null) => says(twin, 0, { kind: 'observation', twin, value, simulated } as Partial<Reading>);

describe('an air handler with a reheat coil in every room', () => {
  const part = (id: string, category: string, zones?: string[]) => ({ id, name: id, category, zones }), rooms = ['zone:a', 'zone:b'], all = rooms;
  const net = { id: 'air:one', name: 'One', medium: 'air', parts: [part('m', 'outdoor air mixer', all), part('c', 'cooling coil', all), part('f', 'fan', all), part('s', 'splitter', all), part('x', 'mixer', all), part('p', 'heating coil', all), // p: a second way that is not drawn
    ...rooms.flatMap((z) => [part(`t:${z}`, 'air terminal', [z]), part(`r:${z}`, 'heating coil', [z]), part(z, 'zone', [z])])],
    links: [['m', 'c'], ['m', 'p'], ['p', 'f'], ['c', 'f'], ['f', 's'], ...rooms.flatMap((z) => [['s', `t:${z}`], [`t:${z}`, `r:${z}`], [`r:${z}`, z], [z, 'x']]), ['x', 'm']].map(([from, to]) => ({ from, to })) };
  const model = { zones: rooms.map((id) => ({ id, name: id })), networks: [net], alone: [] } as unknown as Model;
  it('keeps the coils in the rooms, and every line ends at something that is drawn', () => {
    const family = families(model)[0], plant = drawingOf(model, null, family, family.items[0]), ids = plant.nodes.map((n) => n.id);
    expect(ids).toContain('rooms:air:one');
    expect(ids.filter((i) => i.startsWith('r:'))).toEqual([]);
    expect(plant.edges.flatMap((e) => [e.from, e.to]).filter((i) => !ids.includes(i))).toEqual([]);
    expect(plant.edges.filter((e) => e.to === 'rooms:air:one').map((e) => e.from)).toEqual(['f']);
    expect(() => pointsOf(plant, model, null, 0, realOf(plant, []), null)).not.toThrow();
  });
});
describe('one drawing for each kind of system', () => {
  const kinds = families(model);
  it('has one entry for a kind, and a list of its members in the order of their numbers', () => {
    expect(kinds.map((f) => [f.label, f.items.length])).toEqual([['Air handler', 1], ['VAV box', 12], ['VAV box with reheat', 2], ['Hot water', 1]]);
    expect(kinds[1].items.map((i) => i.name).slice(0, 3)).toEqual(['Room 1', 'Room 2', 'Room 3']);
  });
  it('draws the same parts at the same places for every member', () => {
    const [a, b] = [0, 11].map((i) => drawingOf(model, day, kinds[1], kinds[1].items[i]).nodes.map((n) => [n.id, n.x, n.y]));
    expect(a).toEqual(b);
    expect(a.map((n) => n[0])).toEqual(['box:air', 'box:damper', 'box:room']);
    expect(drawingOf(model, day, kinds[2], kinds[2].items[0]).nodes.map((n) => n.label)).toEqual(['Air handler', 'Damper', 'Reheat', 'Room']);
  });
  it('puts what was read beside what EnergyPlus says, and never one for the other', () => {
    const plant = drawingOf(model, day, kinds[1], kinds[1].items[1]), real = realOf(plant, [seen('room_2.temp_c', 23, 21), seen('box_2.damper_fraction', 0.7, 0.4), seen('box_2.outlet_flow_kg_s', null, 0.2), seen('ahu.supply_temp_c', 13.5, 13)]);
    const rows = Object.fromEntries(pointsOf(plant, model, day, 0, real, null).map((r) => [r.label, [r.way, r.real, r.model]]));
    expect(rows).toEqual({ 'Room temperature': ['read', 23, 21], 'Air from the air handler': ['read', 13.5, 13], Damper: ['output', 70, 40], 'Air flow': ['read', null, 0.2], 'Air to the room': ['read', null, null] });
    expect(real.parts['box:damper']).toMatchObject({ on: true, says: '70%' });
    const outside = pointsOf(plant, model, day, 0, realOf(plant, [seen('outdoor_temp', 3, null)].map((r) => ({ ...r, twin: 'weather.dry_bulb_c', source: 'web' as const, event: '2026-01-01T10:45:00Z' }))), null).filter((r) => r.label === 'Outdoor air');
    expect(outside).toEqual([{ label: 'Outdoor air', way: 'web', kind: 'temp', real: 3, model: null, at: '2026-01-01T10:45:00Z' }]); // it is no measurement of this building, and the table says so
    expect(pointsOf(plant, model, day, 0, null, null).every((r) => r.real === null)).toBe(true); // a simulated day has no sensors
  });
  it('compares the heating relay with every heat of the unit', () => {
    const unit: Plant = { width: 1, height: 1, edges: [], nodes: [{ ...node('h:dx', 'heat', 'Heating'), main: 'compressor_heating_w' }, { ...node('h:supp', 'heat', 'Backup heat'), main: 'backup_heating_w' }] };
    const cold = { ...day, series: { compressor_heating_w: [0], backup_heating_w: [0] } }, real = realOf(unit, [says('heat_relay', 1), seen('compressor_heating_w', null, 0), seen('backup_heating_w', null, 900)]);
    expect(pointsOf(unit, model, cold, 0, real, null)).toEqual([{ label: 'Heating relay', way: 'write', kind: 'state', real: 1, model: 1 }, { label: 'Backup heat', way: 'read', kind: 'state', real: null, model: 1 }]);
  });
  it('gives no difference between values of different times', () => {
    const plant = drawingOf(model, day, kinds[1], kinds[1].items[1]), rows = (comparable: boolean) => pointsOf(plant, model, day, 0, realOf(plant, [{ ...seen('room_2.temp_c', 25, 21), comparable }]), null).filter((r) => r.label === 'Room temperature');
    expect(rows(true).map((r) => apart(r, 'C'))).toEqual([{ text: '+4.0°', far: true }]);
    expect(rows(false).map((r) => [r.real, r.model, apart(r, 'C')])).toEqual([[25, 21, null]]); // both are shown, and nothing is said about them
  });
  it('shows the setpoints of the thermostat as written', () => {
    const plant = drawingOf(model, day, kinds[1], kinds[1].items[1]), rows = pointsOf(plant, model, day, 0, realOf(plant, []), { heat_c: 20, cool_c: 24, held: false, writes: 'relays' });
    expect(rows.filter((r) => r.way === 'write').map((r) => [r.label, r.real])).toEqual([['Heat to', 20], ['Cool to', 24]]);
  });
  it('says how far apart they are', () => {
    const row = { label: '', way: 'read', kind: 'temp', real: 21, model: 20 } as const;
    expect([apart(row, 'C'), apart(row, 'F'), apart({ ...row, real: null }, 'C')]).toEqual([{ text: '+1.0°', far: false }, { text: '+1.8°', far: false }, null]);
    expect(apart({ ...row, kind: 'state', real: 1, model: 0 }, 'C')).toEqual({ text: 'differs', far: true });
  });
});
