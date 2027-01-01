import { afterEach, describe, expect, it, vi } from 'vitest';
import { around, middle, step } from './data';
import { devicesOf, heard, hold, type LinkPoint, type Seen, setTo, valuesOf } from './edge';

const MIN = 60000, now = 1e12, f = (x: number) => (x - 32) / 1.8;
const points: LinkPoint[] = [{ point: 'zone_temp', kind: 'observation', twin: 'zone_temp_c' }, { point: 'outdoor_temp', kind: 'observation', twin: 'weather.dry_bulb_c' }, { point: 'heating_setpoint_c', kind: 'command', twin: 'heating_setpoint_c' }, { point: 'valve:cc', kind: 'feedback', twin: null }];
const seen = (at: number, twin: Seen['values'] extends infer V | null ? (V extends { twin: infer T } ? T : never) : never = null) => ({ format: 'edge-values/v1', at, values: { zone_temp: { value: 21, at }, outdoor_temp: { value: 3, at, source: 'web' }, heating_setpoint_c: { value: 20, at }, 'valve:cc': { value: 40, at } }, twin });

describe('one setpoint', () => {
  it('every press changes the number on the screen by one', () => {
    for (const unit of ['F', 'C'] as const) for (const from of [f(72), f(72.5), 21.4, 20]) for (const by of [1, -1] as const) {
      const shown = (c: number) => Number((unit === 'F' ? c * 1.8 + 32 : c).toFixed(0));
      expect(shown(step(from, by, unit))).toBe(shown(from) + by);
    }
  });
  it('is the middle of what the service works with', () => { const pair = around(f(72), 10 / 9); expect(pair.map((c) => Math.round(c * 1.8 + 32))).toEqual([71, 73]); expect(middle(pair)).toBeCloseTo(f(72)); });
  it('the newest order counts until the service has it, and an order that ended does not', () => {
    const status = { setpoints: { heat_c: 20, cool_c: 22 } } as Seen['status'];
    expect(setTo({ status, values: null, hold: null }, now)).toBe(21);
    expect(setTo({ status, values: null, hold: { heat_c: 22, cool_c: 24, until: null } }, now)).toBe(23);
    expect(setTo({ status, values: null, hold: { heat_c: 22, cool_c: 24, until: now - 1 } }, now)).toBe(21);
    expect(setTo({ status: null, values: null, hold: null }, now)).toBeNull();
  });
});

describe('values', () => {
  it('measured and simulated stay apart, and an order is never shown as measured', () => {
    const v = valuesOf(points, seen(now, { at: now, values: { zone_temp: 20.5 } }), now);
    expect([v.real('zone_temp_c'), v.sim('zone_temp_c'), v.real('outdoor_temp_c'), v.real('valve:cc'), v.real('heating_setpoint_c'), v.twin]).toEqual([21, 20.5, 3, 40, null, true]);
  });
  it('old values go, the weather of a service after an hour', () => {
    const v = valuesOf(points, seen(now - 10 * MIN, { at: now - 10 * MIN, values: { zone_temp: 20.5 } }), now);
    expect([v.real('zone_temp_c'), v.sim('zone_temp_c'), v.real('outdoor_temp_c'), v.twin]).toEqual([null, null, 3, false]);
    expect(valuesOf(points, seen(now - 61 * MIN), now).real('outdoor_temp_c')).toBeNull();
    expect(valuesOf(points, null, now).twin).toBe(false);
  });
  it('the weather of a service does not make the device look alive', () => {
    const only = { ...seen(now), values: { outdoor_temp: { value: 3, at: now, source: 'web' } } };
    expect([heard(only, null), heard(seen(now - MIN), null)]).toEqual([0, now - MIN]);
  });
  it('a device has the rooms whose points are on it', () => {
    const slug = (id: string) => id.slice(5), zones = [{ id: 'zone:a' }, { id: 'zone:b' }];
    expect(devicesOf({ devices: [{ id: '1', name: 'One', points: ['b', 'b.damper_fraction'] }, { id: '2', name: 'Plant', points: ['cc'] }] }, zones, slug).map((d) => d.rooms)).toEqual([[1], []]);
    expect(devicesOf({ devices: [{ id: '1', name: 'FEC', points: ['zone_temp'] }] }, [zones[0]], slug)[0].rooms).toEqual([0]);
  });
});

describe('an order', () => {
  afterEach(() => vi.unstubAllGlobals());
  const platform = (run: object) => { const asked: [string, RequestInit | undefined][] = []; vi.stubGlobal('fetch', async (url: string, o?: RequestInit) => { asked.push([url, o]); return new Response(JSON.stringify(o?.method === 'POST' ? { pid: 7 } : { runs: [{ pid: '6', state: 'STATE_ERROR' }, { pid: '7', ...run }] })); }); return asked; };
  it('is one setpoint to the hook of the thermostat', async () => {
    const asked = platform({ state: 'STATE_SUCCESS' });
    await hold(22);
    expect(asked[0][0]).toBe('/api/v1/apps/energyplus-twin/hooks/thermostat');
    expect(JSON.parse(asked[0][1]!.body as string)).toEqual({ action: 'hold', setpoint_c: '22', by: 'thermostat on the page' });
  });
  it('that the hook refuses says why', async () => { platform({ state: 'STATE_ERROR', results: { x: { error: { message: 'too warm' } } } }); await expect(hold(40)).rejects.toThrow('too warm'); });
});
