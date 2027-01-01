import { afterEach, describe, expect, it, vi } from 'vitest';
import { ServerController } from './controllers';
import { pageFor } from './page';
import { mergeConfig } from './twinConfig';
import { saveToken, TwinServer } from './twinServer';
import { callOf, duration, pinsOf, residual, signed, surfacesOf } from './twinView';

const none = { runId: null, call: null, check: null, finished: false, published: null };

describe('page choice', () => {
  it('keeps the BOPTEST page where it was and opens the twin elsewhere', () => {
    expect(pageFor('', 'flask')).toBe('boptest');
    expect(pageFor('', 'nf')).toBe('twin');
    expect(pageFor('', 'server')).toBe('twin');
    expect(pageFor('?twin=http://x:5010', 'flask')).toBe('twin');
    expect(pageFor('?boptest=http://x:5000', 'nf')).toBe('boptest');
  });
});

describe('settings', () => {
  it('takes the page address first, then the file, then the last server', () => {
    expect(mergeConfig('?combined=true', { combined: 'yes' as never }, null)).toMatchObject({ combined: false }); // only the file on the device says so
    expect(mergeConfig('', {}, null)).toEqual({ combined: false, twin: '', zoneTemp: '', zoneTempUnit: '', heatRelay: '', coolRelay: '', startAt: 'now', bindings: [] });
    const file = { twin: 'http://file:5010/', zoneTemp: 'ai.1', heatRelay: 'bo.1' };
    expect(mergeConfig('', file, 'http://last:5010')).toMatchObject({ twin: 'http://file:5010', zoneTemp: 'ai.1', heatRelay: 'bo.1', coolRelay: '' });
    expect(mergeConfig('?twin=http://url:5010/&bench=ZN-T&bench_unit=f', file, null)).toMatchObject({ twin: 'http://url:5010', zoneTemp: 'ZN-T', zoneTempUnit: 'F' });
    expect(mergeConfig('', {}, 'http://last:5010').twin).toBe('http://last:5010');
    for (const bad of ['/api/v2/command?x=', 'http://nf/api/v2/command', 'http://nf/x/../api/v2', 'http://nf?x=', 'http://nf/#', 'http://a:b@nf', 'http://nf/%2e%2e/api', 'javascript:1', 'nf:5010']) {
      expect(mergeConfig(`?twin=${encodeURIComponent(bad)}`, {}, null).twin).toBe('');
      expect(mergeConfig(`?twin=${encodeURIComponent(bad)}`, file, bad).twin).toBe('http://file:5010');
    }
    // A page that only watches: no address and no older settings file brings an output or another sensor back.
    const old = { ...file, bindings: [{ id: 'zone_temp', real_point: 'ai.1' }, { id: 'heat_call', real_point: 'bo.1' }, { id: 'cool_call', real_point: 'bo.2' }] };
    const watch = mergeConfig('?heatRelay=bo.7&coolRelay=bo.8&zoneTemp=ai.9&bench=ai.9&bench_unit=C&twin=http://url:5010', old, null, true);
    expect(watch).toMatchObject({ twin: 'http://url:5010', zoneTemp: 'ai.1', heatRelay: '', coolRelay: '' });
    expect(watch.bindings.map((b) => b.id)).toEqual(['zone_temp']);
  });
});

describe('real against simulated', () => {
  it('shows real minus simulated in the unit on screen', () => {
    expect(residual(21, 20, 'C')).toBe(1);
    expect(residual(20, 21, 'F')).toBeCloseTo(-1.8);
    expect(residual(null, 20, 'C')).toBeNull();
    expect([signed(1.23), signed(-1.8), signed(0.01), signed(null)]).toEqual(['+1.2', '−1.8', '0.0', '—']);
  });

  it('adds the real pin only when there is a sensor and marks its source', () => {
    expect(pinsOf(null, null).map((p) => p.source)).not.toContain('real');
    const pins = pinsOf({ zone_temp_c: 20 }, { c: 21, label: 'Real zone' });
    expect(pins.find((p) => p.id === 'real')).toMatchObject({ valueC: 21, source: 'real' });
    expect(pins.find((p) => p.id === 'zone')).toMatchObject({ valueC: 20 });
    expect(pins.find((p) => p.id === 'south')!.valueC).toBeNull(); // never made up
  });
});

describe('simulator values', () => {
  it('colours only the faces that have a value', () => {
    const map = surfacesOf({ roof_in_c: 19, roof_out_c: -5, floor_in_c: null });
    expect(map.get('CEILING')).toBe(19);
    expect(map.get('ROOFSOUTH')).toBe(-5);
    expect(map.has('FLOOR')).toBe(false);
  });

  it('takes the call of the platform, else what the unit does', () => {
    expect(callOf({ ...none, call: { heating: false, cooling: true } }, { heating_power_w: 900 })).toBe('cool');
    expect(callOf(none, { heating_power_w: 900 })).toBe('heat');
    expect(callOf(none, { heating_power_w: 0, cooling_power_w: 0 })).toBe('none');
    expect(callOf(none, null)).toBeNull();
  });

  it('writes times shortly', () => expect([duration(5), duration(600), duration(86400), duration(null)]).toEqual(['5 s', '10 min', '24.0 h', '—']));
});

describe('twin without a platform', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('talks to the server only, with a new key for every write', async () => {
    const calls: { url: string; body: unknown; key: string }[] = [];
    vi.stubGlobal('fetch', async (url: string, init: RequestInit) => {
      calls.push({ url, body: JSON.parse(String(init.body)), key: (init.headers as Record<string, string>)['Idempotency-Key'] });
      return new Response(JSON.stringify({ run_id: 'r1' }), { status: 201 });
    });
    const c = new ServerController(new TwinServer('http://x'), 'energyplus_builtin', 'EnergyPlus built-in thermostat', 'Twin host');
    const command = { sp: { heat: 20, cool: 22 }, fan: 'on' as const };
    expect((await c.start('fast', '01-15', command)).runId).toBe('r1');
    await c.control('r1', 'fast', { ...command, fan: 'auto' });
    expect(calls[0]).toMatchObject({ url: 'http://x/api/runs', body: { clock_mode: 'batch', duration_s: 86400, controller_id: 'energyplus_builtin', inputs: { heating_setpoint_c: 20, cooling_setpoint_c: 22, fan_override: 1 }, config: { start_at: '01-15' } } });
    expect(calls[1]).toMatchObject({ url: 'http://x/api/runs/r1/inputs', body: { inputs: { fan_override: null } } });
    expect(calls[0].key).not.toBe(calls[1].key);
  });

  it('waits longer for a start, a write and a stop than the server does', async () => {
    const timeout = vi.spyOn(AbortSignal, 'timeout');
    vi.stubGlobal('fetch', async () => new Response('{}'));
    const server = new TwinServer('http://a');
    for (const send of [() => server.create({}), () => server.write('r', {}), () => server.stop('r')]) {
      await send();
      expect(timeout.mock.lastCall![0]).toBeGreaterThan(15000);
    }
  });
  it('works where the browser blocks storage, and keeps the token of each server apart', async () => {
    vi.stubGlobal('sessionStorage', undefined);
    const sent: (string | undefined)[] = [];
    vi.stubGlobal('fetch', async (_url: string, options: RequestInit) => {
      sent.push((options.headers as Record<string, string> | undefined)?.Authorization);
      return new Response('{"ok": true}');
    });
    saveToken('http://a', 'secret');
    await new TwinServer('http://a').health();
    await new TwinServer('http://b').health();
    saveToken('http://a', '');
    await new TwinServer('http://a').health();
    expect(sent).toEqual(['Bearer secret', undefined, undefined]);
  });
  it('passes on what the server says', async () => {
    vi.stubGlobal('fetch', async () => new Response(JSON.stringify({ error: 'busy' }), { status: 409 }));
    await expect(new TwinServer('').health()).rejects.toThrow('busy');
  });
});
