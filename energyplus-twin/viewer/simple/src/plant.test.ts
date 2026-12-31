import { describe, expect, it } from 'vitest';
import type { Reading } from './link';
import { type Edge, type Kind, type Node, type Plant, realOf } from './plant';

const node = (id: string, kind: Kind, label: string = kind): Node => ({ id, kind, label, name: '', x: 0, y: 0, w: 1, h: 1, extra: [] });
const edge = (id: string, from: string, to: string, temp?: string, medium: 'air' | 'water' = 'air'): Edge => ({ id, from, to, medium, temp });
const says = (point: string, value: number, more: Partial<Reading> = {}): Reading => ({ point, kind: 'feedback', twin: null, unit: null, value, age_s: 20, simulated: null, ...more });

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
