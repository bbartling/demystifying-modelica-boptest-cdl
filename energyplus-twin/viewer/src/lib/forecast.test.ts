import { afterEach, describe, expect, it, vi } from 'vitest';
import { comparable, band, type Binding, clock, type Graph, layout, lines, offsetAt, pointsOf, startForecast, ticks } from './forecast';
import { TwinServer } from './twinServer';

const at = (m: number) => new Date(Date.UTC(2026, 6, 15, 12, m)).toISOString();
const id = (v: number) => v;

describe('drawing a series', () => {
  it('leaves a gap where a value or a minute is missing', () => {
    const d = lines([{ target: at(0), v: 1 }, { target: at(1), v: 2 }, { target: at(2), v: null }, { target: at(3), v: 3 }, { target: at(9), v: 4 }], () => 0, id);
    expect(d.match(/[ML]/g)).toEqual(['M', 'L', 'M', 'M']);
  });
  it('draws the band in pieces', () => {
    const d = band([{ target: at(0), low: 1, high: 2 }, { target: at(1), low: 1, high: 2 }, { target: at(2), low: null, high: null }, { target: at(3), low: 1, high: 2 }], () => 0, id);
    expect(d.match(/Z/g)).toHaveLength(2);
  });
  it('finds round ticks, also for a flat line', () => {
    expect(ticks(20.2, 24.1)).toEqual([21, 22, 23, 24]);
    expect(ticks(5, 5).length).toBeGreaterThan(0);
  });
});

const bound = (point: string, object: string, status = 'ok') => ({ point, object, status }) as Binding;
const graph = (n: number): Graph => {
  const zones = Array.from({ length: n }, (_, i) => ({ id: `zone:${i}`, name: `Room ${i}` }));
  return {
    zones,
    equipment: [
      { id: 'loop', category: 'air loop', name: 'AHU', serves: zones.map((z) => z.id) }, { id: 'sys', category: 'cooling coil system', name: 'S', parent: 'loop' },
      { id: 'fan', category: 'fan', name: 'Fan', parent: 'loop' }, { id: 'cc', category: 'cooling coil', name: 'CC', parent: 'sys' }, { id: 'hc', category: 'heating coil', name: 'HC', parent: 'loop' },
      ...zones.flatMap((z, i) => [{ id: `adu:${i}`, category: 'air distribution unit', name: 'ADU', serves: [z.id] }, { id: `vav:${i}`, category: 'air terminal', name: `VAV ${i}`, parent: `adu:${i}`, serves: [z.id] }, { id: `rh:${i}`, category: 'heating coil', name: 'RH', parent: `vav:${i}`, serves: [z.id] }]),
    ],
    connections: [{ from: 'cc', to: 'hc' }, { from: 'hc', to: 'fan' }],
    bindings: [bound('T0', 'zone:0'), bound('Heat0', 'rh:0'), bound('SAT', 'loop'), bound('Bad', 'zone:0', 'unit')],
  };
};

it('shows the time of the building', () => {
  expect(clock('2026-07-15T06:00:00Z', 'America/Chicago')).toBe('15 Jul, 01:00');
  expect(clock('2026-01-15T06:00:00Z', 'America/Chicago')).toBe('15 Jan, 00:00');
  expect(clock('2026-07-15T06:00:00Z', null)).toBe('15 Jul, 06:00 UTC');
  expect(offsetAt(Date.parse('2026-07-15T06:00:00Z'), 'Asia/Kolkata')).toBe(5.5 * 3600e3);
});

describe('the schematic', () => {
  it('follows the air of the graph and holds any number of zones', () => {
    for (const n of [1, 2, 7]) {
      const l = layout(graph(n), 'loop');
      expect(l.places.filter((p) => p.kind === 'unit').map((p) => p.id)).toEqual(['cc', 'hc', 'fan']);
      expect(l.places.filter((p) => p.kind === 'zone')).toHaveLength(n);
      expect(new Set(l.places.map((p) => `${p.column}/${p.row}`)).size).toBe(l.places.length);
      expect(l.links).toContainEqual(['fan', 'vav:0']);
    }
  });
  it('gives the values of a reheat coil to its terminal and leaves unusable points out', () => {
    const g = graph(2);
    const drawn = new Set(layout(g, 'loop').places.map((p) => p.id));
    expect(pointsOf(g, 'vav:0', drawn).map((b) => b.point)).toEqual(['Heat0']);
    expect(pointsOf(g, 'zone:0', drawn).map((b) => b.point)).toEqual(['T0']);
  });
});

it('compares only forecasts of the same minutes of the same recording', () => {
  const a = { trace_id: 't', first_issue_at: '1', last_target: '9' } as never as Parameters<typeof comparable>[0];
  expect(comparable(a, { ...a })).toBe(true);
  for (const other of [{ ...a, trace_id: 'u' }, { ...a, first_issue_at: '2' }, { ...a, last_target: '8' }, null]) expect(comparable(a, other)).toBe(false);
});

describe('starting a forecast', () => {
  afterEach(() => vi.unstubAllGlobals());
  const answers = (...given: (number | 'lost')[]) => {
    const keys: string[] = [];
    vi.stubGlobal('fetch', async (_url: string, init: RequestInit) => {
      keys.push((init.headers as Record<string, string>)['Idempotency-Key']);
      const next = given.shift();
      if (next === 'lost') throw new TypeError('Failed to fetch');
      return new Response(JSON.stringify(next === 202 ? { forecast_id: 'f1' } : { error: 'busy' }), { status: next });
    });
    return keys;
  };
  const body = { trace_id: 't', intervals: 60 };

  it('keeps the key until the server accepts it, also after a lost answer and a full queue', async () => {
    const keys = answers('lost', 429, 202, 202);
    await expect(startForecast(new TwinServer('http://a'), body)).rejects.toThrow();
    await expect(startForecast(new TwinServer('http://a'), { ...body })).rejects.toThrow();
    expect((await startForecast(new TwinServer('http://a'), body)).forecast_id).toBe('f1');
    expect(new Set(keys).size).toBe(1);
    await startForecast(new TwinServer('http://a'), body); // a new wish after the first one was met
    expect(keys[3]).not.toBe(keys[0]);
  });
  it('keeps the key of a lost start while another one is accepted', async () => {
    const keys = answers('lost', 202, 202);
    const at = (minutes: number) => startForecast(new TwinServer('http://d'), { ...body, intervals: minutes });
    await expect(at(60)).rejects.toThrow();
    await at(61);
    await at(60);
    expect(keys[2]).toBe(keys[0]);
    expect(keys[1]).not.toBe(keys[0]);
  });
  it('takes a new key when something else is asked, or another server', async () => {
    const keys = answers('lost', 'lost', 'lost');
    for (const [url, minutes] of [['http://b', 60], ['http://b', 61], ['http://c', 61]] as const) await expect(startForecast(new TwinServer(url), { ...body, intervals: minutes })).rejects.toThrow();
    expect(new Set(keys).size).toBe(3);
  });
});
