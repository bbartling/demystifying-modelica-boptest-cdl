import { describe, expect, it } from 'vitest';
import type { Binding, Change, Graph, Row } from './forecast';
import { ageOf, coverageOf, deviationOf, expiredOf, firstPlace, HOME, linesOf, type Link, linkAfter, loopOf, missingOf, pageForCall, pageOf, type Place, placeOf, readAddress, readBills, reallyEnded, type Reference, referencesFor, seenWords, targetsOf, type Told, unusableOf, walked, withheldOf, writeAddress, zoneOf } from './operator';

const bind = (point: string, object: string | null, zones: string[], more: Partial<Binding> = {}): Binding => ({ point, kind: 'observation', twin: `${point}.twin`, unit: null, twin_unit: null, status: 'ok', why: '', candidates: [], object, node: null, zones, equipment: [], ...more });
const graph: Graph = {
  zones: [{ id: 'z:a', name: 'A' }, { id: 'z:b', name: 'B' }],
  equipment: [{ id: 'loop', category: 'air loop', name: 'AHU', serves: ['z:a', 'z:b'] }, { id: 'system', category: 'cooling coil system', name: 'S', parent: 'loop', serves: ['z:a', 'z:b'] }, { id: 'coil', category: 'cooling coil', name: 'C', parent: 'system', serves: ['z:a', 'z:b'] },
    { id: 'vav', category: 'air terminal', name: 'V', serves: ['z:b'] }, { id: 'reheat', category: 'heating coil', name: 'R', parent: 'vav', serves: ['z:b'] }],
  connections: [], bindings: [bind('B-HEAT', 'reheat', ['z:b']), bind('B-FLOW', 'vav', ['z:b']), bind('B-T', 'z:b', ['z:b']), bind('OA', null, []), bind('SP', 'z:b', ['z:b'], { kind: 'command' }), bind('SPA', 'z:a', ['z:a'], { kind: 'command' })],
};
const row = (k: number, more: Partial<Row> = {}): Row => ({ k, target: '', status: 'issued', predicted: 1, simulated: 1, measured: 1, last_known: 1, band: null, gap: null, outside: null, ...more });

describe('address', () => {
  it('brings back every part, also ids with colons, spaces and signs', () => {
    const a = { ...HOME, forecast: 'f-1', minute: 0, object: 'zone:zone_b & c', point: 'ZB T+1', reference: 'r', alert: 'ZB-T/deviation/2026-07-14T14:15:00+00:00', view: 'calibrate' as const };
    expect(readAddress(writeAddress(a))).toEqual(a);
  });
  it('leaves other addresses alone and ignores what is no minute', () => {
    expect(readAddress('#section')).toBeNull();
    expect(readAddress('')).toBeNull();
    expect(readAddress('#operator?minute=-3&view=nonsense')).toEqual(HOME);
    expect(writeAddress(HOME)).toBe('#operator');
  });
});

describe('the way through the equipment', () => {
  it('grows, and is cut where it comes back', () => {
    expect(walked(['loop', 'coil'], 'vav')).toEqual(['loop', 'coil', 'vav']);
    expect(walked(['loop', 'coil', 'vav'], 'coil')).toEqual(['loop', 'coil']);
  });
  it('finds the air system, the drawn place and the one zone', () => {
    expect(firstPlace(graph)).toBe('loop');
    expect([loopOf(graph, 'coil'), loopOf(graph, 'reheat'), loopOf(graph, 'z:a')]).toEqual(['loop', 'loop', 'loop']);
    expect(placeOf(graph, 'reheat', new Set(['vav', 'coil']))).toBe('vav');
    expect(placeOf(graph, 'system', new Set(['vav', 'coil']))).toBe('');
    expect([zoneOf(graph, 'reheat'), zoneOf(graph, 'z:a'), zoneOf(graph, 'coil')]).toEqual(['z:b', 'z:a', '']);
  });
  it('gives own points before those of parts, and never those of a neighbour', () => {
    expect(targetsOf(graph, 'vav', ['B-HEAT', 'B-FLOW', 'B-T']).map((b) => b.point)).toEqual(['B-FLOW', 'B-HEAT']);
    expect(targetsOf(graph, 'z:b', ['B-T', 'SP']).map((b) => b.point)[0]).toBe('B-T');
    expect(targetsOf(graph, 'coil', ['B-T'])).toEqual([]);
  });
});

describe('marks of the minutes', () => {
  it('joins neighbours with the same reason only', () => {
    expect(withheldOf([row(1), row(2, { status: 'withheld' }), row(3, { status: 'withheld' }), row(4), row(5, { status: 'withheld' })])).toEqual([{ from: 2, to: 3, text: 'withheld' }, { from: 5, to: 5, text: 'withheld' }]);
    expect(unusableOf([row(1, { gap: 'quality bad' }), row(2, { gap: 'no reading in this minute' })]).map((s) => s.text)).toEqual(['quality bad', 'no reading in this minute']);
  });
  it('ends an expired command when it is used again, and counts only commands of the zone', () => {
    const change = (k: number, twin: string, rule: string): Change => ({ k, issue_at: '', twin, requested: 1, used: null, actuator: null, rule });
    const old = 'older than 28800 s: given back to the model';
    expect(expiredOf([change(10, 'SP.twin', old), change(20, 'SP.twin', 'used'), change(30, 'SP.twin', old), change(12, 'SPA.twin', old), change(15, 'SPA.twin', 'refused: too high')], graph.bindings, ['z:b'], 40))
      .toEqual([{ from: 10, to: 19, text: 'SP.twin' }, { from: 30, to: 40, text: 'SP.twin' }]);
    // a fan or coil without a sensor has no zone here; then every expired command is shown
    expect(expiredOf([change(10, 'SP.twin', old), change(12, 'SPA.twin', old)], graph.bindings, [], 40).map((s) => s.text)).toEqual(['SP.twin', 'SPA.twin']);
  });
  it('keeps the page still while the cursor moves inside it', () => {
    expect([pageOf(1440, 61, 60), pageOf(1440, 119, 60), pageOf(1440, 1439, 60), pageOf(50, 49, 60), pageOf(50, 3, 0), pageOf(70, 65, 60)]).toEqual([[60, 120], [60, 120], [1380, 1440], [0, 50], [0, 50], [60, 70]]);
  });
});

it('says how old something is, and that a clock runs ahead', () => {
  const now = Date.parse('2026-07-15T12:00:00Z');
  expect(['2026-07-15T11:59:59Z', '2026-07-15T11:00:00Z', '2026-07-14T00:00:00Z', '2026-07-12T12:00:00Z', '2026-07-15T12:10:00Z', null].map((t) => ageOf(t, now))).toEqual(['1 second ago', '1 hour ago', '36 hours ago', '3 days ago', '10 minutes ahead of this computer', 'time not known']);
});

describe('values of a place', () => {
  const none = (needed: string, point: string | null = null): Told => ({ value: null, unit: null, source: 'missing', point, ts: null, age_s: null, quality: null, why: 'no sensor', needed });
  const some = (value: number, point: string): Told => ({ value, unit: 'degC', source: 'simulated', point, ts: '', age_s: 0, quality: 'good' });
  const both = (needed: string) => ({ simulated: none('a run'), measured: none(needed) });
  const side = { temp_c: both('T'), humidity_ratio: both('H'), flow_kg_s: both('F') };
  const place = { entering: { ...side, temp_c: { simulated: some(0, 'v.t'), measured: none('T') } }, leaving: side, heat: { sensible_w: both('three sensors'), total_w: both('three sensors'), what: null }, points: [{ point: 'v.t', label: 'the same point', simulated: some(0, 'v.t'), measured: none('T') }, { point: 'v.x', label: 'X', ...both('X') }] } as unknown as Place;
  it('does not repeat a point, keeps zero as a value and never fills a measurement', () => {
    const rows = linesOf(place);
    expect(rows.map((r) => r.name)).not.toContain('the same point');
    const known = rows.find((r) => r.name === 'Entering temperature')!;
    expect([known.simulated.value, known.measured.source]).toEqual([0, 'missing']);
  });
  it('names once what would supply several values', () => {
    expect(missingOf(linesOf(place)).map((m) => [m.needed, m.names])).toEqual([['X', ['X']], ['H', ['Entering humidity ratio', 'Leaving humidity ratio']], ['F', ['Entering air flow', 'Leaving air flow']], ['T', ['Leaving temperature']], ['three sensors', ['Sensible heat', 'Total heat']]]);
  });
});

it('a reference of another model, or with the judged day in it, is not offered, and the reason is given', () => {
  const ref = (reference_id: string, sha256: string, ...days: string[]) => ({ reference_id, model: { sha256 }, forecasts: days.map((forecast_id) => ({ forecast_id })) }) as unknown as Reference;
  const { usable, refused } = referencesFor([ref('good', 'm', '1', '2'), ref('own', 'm', '1', 'f'), ref('other', 'n', '1')], { forecast_id: 'f', model: { sha256: 'm' } as never });
  expect(usable.map((r) => r.reference_id)).toEqual(['good']);
  expect(refused.map((r) => [r.reference.reference_id, r.why.split(',')[0]])).toEqual([['own', 'this day is one of its healthy days'], ['other', 'it was learned with another model']]);
});

describe('connection', () => {
  const ok: Link = { state: 'ok', at: 100, error: '' }, lost = linkAfter(ok, { ok: false, status: 0, error: 'No answer' });
  it('keeps the time of the old values until somebody asks for new ones', () => {
    expect(lost).toEqual({ state: 'lost', at: 100, error: 'No answer' });
    const back = linkAfter(lost, { ok: true, now: 200 });
    expect(back).toMatchObject({ state: 'back', at: 100 });
    expect(linkAfter(back, { ok: true, now: 300 })).toMatchObject({ state: 'back', at: 100 });
  });
  it('needs no question when nothing had been read, and drops everything when the token is refused', () => {
    expect(linkAfter(linkAfter({ state: 'first', at: null, error: '' }, { ok: false, status: 0, error: 'x' }), { ok: true, now: 5 })).toEqual({ state: 'ok', at: 5, error: '' });
    expect(linkAfter(ok, { ok: false, status: 401, error: 'send a token' })).toMatchObject({ state: 'refused', at: null });
    expect(linkAfter(ok, { ok: false, status: 500, error: 'broken' }).state).toBe('lost');
  });
});

it('leads a call of the server to the page that does it, or says that there is none', () => {
  expect(['POST /api/calibration/bills', 'POST /api/model/candidates/1/check', 'POST /api/model/imports/1/verify-calibration', 'GET /api/calibration/fits/2'].map(pageForCall)).toEqual(['calibrate', 'import', null, 'calibrate']);
});

describe('bills as text', () => {
  it('reads irregular periods of two fuels with a head line', () => {
    expect(readBills('meter,fuel,from,to,value,unit,estimated\nE1,electricity,2025-01-06,2025-02-04,1897.5,kWh\n\nG1; gas; 2025-01-08; 2025-02-07; 212; therm; yes\n')).toEqual([
      { meter: 'E1', fuel: 'electricity', start: '2025-01-06', end: '2025-02-04', value: 1897.5, unit: 'kWh', estimated: false }, { meter: 'G1', fuel: 'natural_gas', start: '2025-01-08', end: '2025-02-07', value: 212, unit: 'therm', estimated: true }]);
  });
  it('stops at the line that it can not read, and guesses nothing', () => {
    expect(() => readBills('E1,electricity,2025-01-06,2025-02-04,1897,kWh\nE1,steam,2025-02-04,2025-03-04,1,kWh')).toThrow('Line 2: the fuel is electricity or gas');
    expect(() => readBills('E1,electricity,01/06/2025,2025-02-04,1897,kWh')).toThrow('Line 1: write days');
    expect(() => readBills('E1,electricity,2025-01-06,2025-02-04,1 897,kWh')).toThrow('is no number');
    expect(() => readBills('E1,electricity,2025-01-06,2025-02-04,,kWh')).toThrow('is no number');
    expect(() => readBills('\n')).toThrow('no bill');
  });
});

describe('a deviation in words', () => {
  const of = (kind: string, test: string, sign: number, largest: number, limit: number, unit: string | null = 'degC') => Object.values(deviationOf({ kind, test, sign, largest, limit }, unit)).join(' | ');
  it('names what was compared, each in its own unit', () => {
    expect(of('deviation', 'level', 1, 1.12, 0.11)).toBe('Reads more than on healthy days | +1.1 K | 0.11 K');
    expect(of('deviation', 'jump', -1, -0.8, 0.3)).toBe('Moved down all at once | -0.8 K | 0.3 K');
    expect(of('deviation', 'against ZA-DAT', 1, 0.5, 0.2)).toBe('Reads more than ZA-DAT at a terminal says | +0.5 K | 0.2 K');
    expect(of('deviation', 'for the opening', -1, Math.log(0.6), Math.log(1.25), 'kg/s')).toBe('Less air than the opening of the damper gives | -40 % | -20 % to +25 %');
    expect(of('lag', 'lag', 1, 20, 5)).toBe('Readings are late | 20 min | 5 min');
  });
  it('does not call a sensor that stands still too low', () => {
    expect(of('still', 'still', 0, 0, 60)).toBe('Reading does not move | for 60 min or more | less than 60 min without a change');
  });
});

describe('what silence is worth', () => {
  it('names the points that were judged for less than half of the day', () => {
    expect(coverageOf({ A: 0.9, B: 0.2, C: 0 }, [{ point: 'C', minutes: 720, reasons: [{ reason: 'no good reading in this minute', minutes: 700 }, { reason: 'x', minutes: 20 }] }]))
      .toEqual({ none: false, points: [{ point: 'C', share: 0, why: 'no good reading in this minute' }, { point: 'B', share: 0.2, why: '' }] });
    expect(coverageOf({ A: 0, B: 0 }).none).toBe(true);
  });
  it('does not call a deviation ended when judging only stopped', () => {
    expect(['back inside the limit for 15 minutes', 'the value moved again', 'not judged from 2026-07-14T10:05:00+00:00', 'gap in the time before x', 'no reading for 15 minutes'].map(reallyEnded)).toEqual([true, true, false, false, false]);
  });
  it('says that a holdout was looked at, also with other numbers', () => {
    expect(seenWords([])).toBe('');
    expect(seenWords([{ how: 'scored as holdout', same_values: true }, { how: 'scored as holdout', same_values: true }])).toBe('These held back bills were scored as holdout before, so they prove less.');
    expect(seenWords([{ how: 'used for fitting', same_values: false }])).toContain('Bills of the days that are held back');
  });
});
