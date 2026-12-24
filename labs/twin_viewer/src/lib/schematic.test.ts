import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import file from '../../public/schematic.json';
import { Schematic } from '../components/schematic/Schematic';
import { deltaOf, isShown, parseSchematic, port, route, type SchematicNode, type Values } from './schematic';
import { mergeConfig } from './twinConfig';
import { formatSi, quantityOf, toSi } from './units';

const doc = parseSchematic(file);
const sim = { zone_temp_c: 21, supply_air_temp_c: 40, outdoor_temp_c: -1, fan_power_w: 42, compressor_heating_w: 1500, backup_heating_w: 0, cooling_power_w: 0 };
const alone: Values = { sim, real: {}, status: { call: 'Heating', setpoint: 'set to 70.0°F' }, running: true, comparable: true, mode: 'F' };
const wired: Values = {
  ...alone,
  real: {
    zone_temp: { value: 20, name: 'ZN-T', quantity: 'temperature', error: '' },
    supply_air_temp: { value: 39, name: 'DA-T', quantity: 'temperature', error: '' },
    heat_call: { value: 1, name: 'RLY-1', quantity: 'none', error: '' },
  },
};
const draw = (values: Values, d = doc) => renderToStaticMarkup(createElement(Schematic, { doc: d, values }));
const text = (html: string, id: string) => html.match(new RegExp(`data-testid="${id}"[^>]*>(.*?)</text>`))?.[1].replace(/<[^>]+>/g, '');
const node = (id: string) => doc.nodes.find((n) => n.id === id)!;

describe('units of device points', () => {
  it('brings them to SI and back to the screen', () => {
    expect(toSi(102.2, 'DEGREES_FAHRENHEIT')).toBeCloseTo(39);
    expect(toSi(39, 'DEGREES_CELSIUS')).toBe(39);
    expect(toSi(39, 'degC')).toBe(39);
    expect(toSi(0.5, 'INCHES_OF_WATER')).toBeCloseTo(124.5, 1);
    expect(toSi(0.1, 'KILOPASCALS')).toBeCloseTo(100);
    expect(toSi(7, 'PERCENT')).toBe(7);
    expect(quantityOf('PERCENT')).toBe('none');
    expect(formatSi(toSi(-0.139, 'INCHES_OF_WATER'), 'pressure', 'F')).toBe('-0.14 in. w.c.');
    expect(formatSi(124.5, 'pressure', 'C')).toMatch(/^12[45] Pa$/);
    expect([formatSi(0, 'power', 'F'), formatSi(42, 'power', 'F'), formatSi(1500, 'power', 'F'), formatSi(null, 'power', 'F')]).toEqual(['off', '42 W', '1.50 kW', '—']);
  });
});

describe('drawing', () => {
  it('shows both sources and real minus simulated', () => {
    const html = draw(wired);
    expect(text(html, 'sim-discharge_air')).toBe('104.0°F');
    expect(text(html, 'real-discharge_air')).toBe('102.2°F');
    expect(text(html, 'delta-discharge_air')).toBe('Δ = Real − Sim = −1.8 °F');
    expect(text(draw({ ...wired, mode: 'C' }), 'delta-return_air')).toBe('Δ = Real − Sim = −1.0 °C');
    expect(html).toContain('RLY-1');
  });

  it('shows a point that only the building has, in its own unit', () => {
    const one = parseSchematic({ version: 1, title: 'Duct', size: [200, 100], edges: [], nodes: [{ id: 'dp', type: 'duct_sensor', x: 0, y: 0, w: 190, h: 76, label: 'Duct pressure', bind: { real: 'dp' } }] });
    const values: Values = { ...alone, real: { dp: { value: 124.5, name: 'DA-P', quantity: 'pressure', error: '' } } };
    expect(text(draw(values, one), 'real-dp')).toBe('0.50 in. w.c.');
    expect(draw(values, one)).not.toMatch(/class="[^"]*sim|Δ/);
  });

  it('compares only on the live clock and only what is there', () => {
    expect(deltaOf(node('return_air'), { ...wired, comparable: false })).toBeNull();
    expect(deltaOf(node('return_air'), { ...wired, sim: null })).toBeNull();
    expect(text(draw({ ...wired, comparable: false }), 'delta-return_air')).toBe('Δ = Real − Sim = —');
  });

  it('leaves everything amber out without device points', () => {
    const html = draw(alone);
    expect(html).not.toMatch(/class="[^"]*real|Δ|relay/i);
    expect(text(html, 'sim-return_air')).toBe('69.8°F');
    expect(isShown(node('heat_relay'), alone)).toBe(false);
  });

  it('moves air and turns the fan only while the unit runs', () => {
    expect(draw(alone)).toMatch(/data-turning="true"/);
    expect(draw(alone).match(/<animateMotion/g)!.length).toBeGreaterThan(10);
    for (const still of [{ ...alone, running: false }, { ...alone, sim: { ...sim, fan_power_w: 0 } }, { ...alone, sim: null }]) {
      expect(draw(still)).not.toContain('<animateMotion');
      expect(draw(still)).toContain('data-turning="false"');
    }
  });

  it('draws a plant it has never seen', () => {
    const part = (id: string, type: string, x: number) => ({ id, type, x, y: 10, w: 90, h: 80, label: id, unit: 'W', bind: { sim: 'fan_power_w' } });
    const plant = parseSchematic({ version: 1, title: 'Plant', size: [400, 200], nodes: [part('b1', 'boiler', 10), part('p1', 'pump', 200)], edges: [{ id: 'hw', from: 'b1', to: 'p1', medium: 'water_supply', active: 'fan_power_w' }] });
    const html = draw(alone, plant);
    expect(html).toContain('plain-b1');
    expect(html).toMatch(/water_supply" data-testid="edge-hw" data-moving="true"/);
  });
});

describe('graph', () => {
  it('joins edges to the borders of their nodes', () => {
    const box = { x: 100, y: 100, w: 50, h: 40 } as SchematicNode;
    expect([port(box, [0, 120]), port(box, [300, 120]), port(box, [120, 0]), port(box, [120, 500]), port(box, [0, 0])]).toEqual([[100, 120], [150, 120], [120, 100], [120, 140], [100, 120]]);
    const [first, ...rest] = route(doc, doc.edges.find((e) => e.id === 'return_duct')!);
    expect(first).toEqual([430, 515]);
    expect(rest).toHaveLength(3);
  });

  it('says what is wrong with a file', () => {
    expect(() => parseSchematic({})).toThrow('version 1');
    expect(() => parseSchematic({ ...doc, edges: [{ ...doc.edges[0], to: 'attic' }] })).toThrow('attic');
    expect(() => parseSchematic({ ...doc, nodes: [...doc.nodes, doc.nodes[0]] })).toThrow('two nodes');
  });
});

describe('device points in the settings', () => {
  it('reads the list and the older single names alike', () => {
    const list = mergeConfig('', { bindings: [{ id: 'zone_temp', real_point: 'ai.1' }, { id: 'heat_call', real_point: 'bo.1' }, { id: 'supply_air_temp', real_point: 'av.2' }] }, null);
    expect(list).toMatchObject({ zoneTemp: 'ai.1', heatRelay: 'bo.1', coolRelay: '' });
    expect(list.bindings.map((b) => b.id)).toEqual(['zone_temp', 'heat_call', 'supply_air_temp']);
    expect(mergeConfig('', { zoneTemp: 'ai.1', zoneTempUnit: 'F' }, null).bindings).toEqual([{ id: 'zone_temp', real_point: 'ai.1', real_unit: 'F' }]);
    expect(mergeConfig('?zoneTemp=ai.9', { bindings: [{ id: 'zone_temp', real_point: 'ai.1' }] }, null).bindings).toEqual([{ id: 'zone_temp', real_point: 'ai.9' }]);
  });
});
