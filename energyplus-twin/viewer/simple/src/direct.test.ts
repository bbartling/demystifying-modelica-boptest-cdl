import { afterEach, describe, expect, it, vi } from 'vitest';
import { answer, controlOf, type EdgeStatus, fromHere, holdHook, linkOf, newestPairs, tookOf } from './direct';
import { assumedOf, follow, hold, isFresh, type Live, type Pair, trend, verdict, zoneOf } from './link';
import { inkOn, turn } from './data';

const doc = { id: 'shed', name: 'Shed', model_sha256: 'a', calibration: { pass: true }, model: { zones: [] }, days: { winter: { step_min: 10 } } };
describe('the packed site page', () => {
  it('answers from its own building', async () => {
    const from = { twin: '', doc };
    expect(await answer(from, 'buildings')).toEqual([{ id: 'shed', name: 'Shed' }]);
    expect(await answer(from, 'shed/model')).toEqual({ zones: [], calibration: { pass: true }, can_try: false });
    expect(await answer(from, 'shed/day/winter')).toEqual({ step_min: 10 });
    expect(await answer(from, 'shed/live')).toMatchObject({ state: 'off' });
    await expect(answer(from, 'other/model')).rejects.toThrow();
  });
  it('pairs the newest minute that has both', () => {
    const minutes = [{ target: '2026-01-01T10:00:00Z' }, { target: '2026-01-01T10:01:00Z' }], z = { point: 'a', twin: 'a.temp_c', sensor: 'ok', state: ['ok', 'ok'], age_s: [0, 0] }, same = { point: 'a', twin: 'a.temp_c' };
    expect(newestPairs({ minutes, zones: [{ ...z, measured: [20, 21], simulated: [19, null] }, { ...z, measured: [null, null], simulated: [1, 1] }] })).toEqual([{ ...same, at: '2026-01-01T10:00:00.000Z', sensor: 20, model: 19, good: true, held: false }]);
    // the server repeats the last good reading for half an hour: its own time is told, not that of the minute
    expect(newestPairs({ minutes, zones: [{ ...z, state: ['stale', 'stale'], age_s: [540, 600], measured: [20, 20], simulated: [19, 18] }] })).toEqual([{ ...same, at: '2026-01-01T09:51:00.000Z', sensor: 20, model: 18, good: false, held: false }]);
    // the outdoor temperature got too old while the rooms went on: the newest minute is no comparison
    expect(newestPairs({ minutes: [{ ...minutes[0], status: 'issued' }, { ...minutes[1], status: 'withheld' }], zones: [{ ...z, measured: [20, 21], simulated: [19, 15] }] })).toEqual([{ ...same, at: '2026-01-01T10:01:00.000Z', sensor: 21, model: 15, good: true, held: true }]);
    // and when the reading of the room is late in that very minute, the good pair of the minute before is no comparison of now either
    expect(newestPairs({ minutes: [{ ...minutes[0], status: 'issued' }, { ...minutes[1], status: 'withheld' }], zones: [{ ...z, measured: [20, null], simulated: [19, 15] }] })).toEqual([{ ...same, at: '2026-01-01T10:00:00.000Z', sensor: 20, model: 19, good: true, held: true }]);
  });
  it('says when the office runs another model', () => {
    const s = { on: true, connected: true, state: 'running', text: '', clocks: { last_reading_age_s: 1 }, model: { sha256: 'a' } };
    expect([linkOf(s, 'a').state, linkOf(s, 'b').state, linkOf({ ...s, connected: false }, 'a').state, linkOf({ ...s, on: false }, 'b').state]).toEqual(['live', 'other', 'silent', 'off']);
  });
});
describe('what counts as now', () => {
  const now = Date.parse('2026-01-01T10:00:00Z'), pair = (minutes: number, more = {}): Pair => ({ point: 'a', twin: 'a.temp_c', at: new Date(now - minutes * 60000).toISOString(), sensor: 21, model: 20.5, good: true, ...more });
  it('forgets a reading after five minutes, also when no answer comes any more', () => {
    expect([isFresh(pair(1), now), isFresh(pair(6), now), isFresh(pair(1, { good: false }), now), isFresh(pair(-60), now)]).toEqual([true, false, false, false]);
  });
  it('gives a reading without a room to nobody when there are several', () => {
    const zones = [{ id: 'zone:a' }, { id: 'zone:b' }];
    expect([zoneOf(zones, 'zone_temp_c'), zoneOf(zones.slice(0, 1), 'zone_temp_c'), zoneOf(zones, 'b.temp_c')]).toEqual([-1, 0, 1]);
  });
  it('calls made readings practice and never knows more than it can', () => {
    const s = { on: true, connected: true, state: 'running', text: '', clocks: { last_reading_age_s: 1 }, model: { sha256: 'a', weather_sha256: 'w' } };
    expect([linkOf({ ...s, origin: 'synthetic' }, 'a').practice, linkOf({ ...s, origin: 'recorded' }, 'a').source, linkOf(s, 'a', 'other').state]).toEqual([true, 'sensor', 'other']);
  });
  const scored = (n: number, rmse = 0.2, count = 10) => Object.fromEntries(Array.from({ length: count }, (_, i) => [`${i}`, { compared: n, rmse_of_simulation_alone: rmse }]));
  const known = { dry_bulb_c: { value: 1, point: 'o' }, direct_w_m2: { value: 0, point: 's' } };
  const live = (points = scored(60), last: object = { why: [], weather: known }) => ({ raw: { points: Array.from({ length: 10 }, (_, i) => ({ point: `${i}`, kind: 'observation', twin: `${i}.temp_c` })), score: { points }, last } }) as unknown as Live;
  const say = (rooms: Pair[], l = live()) => { const v = verdict(l, rooms, now); return [v.lamp, v.text]; }, all = (n: number, far = 0, more = {}) => Array.from({ length: n }, (_, i) => pair(1, { point: `${i}`, ...(i < far ? { sensor: 24 } : {}), ...more }));
  it('says something about a building only with enough rooms and minutes', () => {
    expect(say(all(10))).toEqual(['green', 'In tune']);
    expect(say(all(1))).toEqual(['amber', '1 of 10 rooms report']);
    expect(say(all(10), live(scored(1)))).toEqual(['amber', 'Not enough readings yet']);
    expect(say(all(10), live(scored(60, 0.2, 1)))).toEqual(['amber', 'Not enough readings yet']); // one room with a history speaks for no other
    expect(say([pair(20)])).toEqual(['red', 'No readings now']);
    expect(say(all(10, 1), live({ ...scored(60), ...scored(60, 4, 1) }))).toEqual(['amber', '1 of 10 rooms off']);
    expect(say(all(10, 4))).toEqual(['amber', '4 of 10 rooms off']); // only now
    expect(say(all(10, 4), live({ ...scored(60), ...scored(60, 4, 4) }))).toEqual(['red', 'Drifting']);
  });
  it('calls nothing in tune while the outdoor temperature is too old, and says why', () => {
    expect(say(all(10, 0, { held: true }), live(scored(60), { why: ['weather.dry_bulb_c is older than 900 s'], weather: known }))).toEqual(['amber', 'Outdoor temperature too old']);
    expect(say(all(10, 10, { held: true }))).toEqual(['amber', 'No comparison now']);
  });
  it('a minute before does not count while the newest prediction is withheld', () => {
    expect(say(all(10), live(scored(60), { status: 'withheld', why: ['weather.dry_bulb_c is older than 900 s'], weather: known }))).toEqual(['amber', 'Outdoor temperature too old']);
  });
  it('counts a room that is off now, also when it has no history', () => {
    const five = (minutes: number) => { const l = live({ ...scored(60, 0.2, 4), 4: { compared: minutes, rmse_of_simulation_alone: 0.2 } }); return { ...l, raw: { ...l.raw, points: l.raw.points.slice(0, 5) } } as Live; }, rooms = (off: number) => [...all(4), pair(1, { point: '4', sensor: 20.5 + off })];
    expect(say(rooms(5), five(29))).toEqual(['amber', '1 of 5 rooms off']);
    expect(say(rooms(5), five(30))).toEqual(['amber', '1 of 5 rooms off']);
    expect(say(rooms(0), five(29))).toEqual(['green', 'In tune']); // four of five have a history, and the fifth is close
  });
  it('says nothing while the model warms up, also with the scores of the link before', () => {
    expect(say(all(10), { ...live(), state: 'warming' })).toEqual(['amber', 'Warming up']);
  });
  it('says which weather EnergyPlus only assumes', () => {
    const l = live(scored(60), { weather: { dry_bulb_c: { value: 1, point: 'o' }, direct_w_m2: { value: 0 }, diffuse_w_m2: { value: 0 }, wind_speed_m_s: { value: 3 }, relative_humidity_pct: { value: 40, point: 'h' } } });
    expect(assumedOf(l)).toEqual(['no sun', 'a light wind']);
    expect(say(all(10), l)).toEqual(['amber', 'Close, with assumed weather']);
    const some = (...names: string[]) => assumedOf(live(scored(60), { weather: Object.fromEntries(['direct_w_m2', 'diffuse_w_m2', 'wind_speed_m_s', 'wind_direction_deg'].map((n) => [n, { value: 600, ...(names.includes(n) ? {} : { point: n }) }])) }));
    expect([some('diffuse_w_m2'), some('direct_w_m2'), some('wind_direction_deg'), some()]).toEqual([['no diffuse sun'], ['no direct sun'], ['wind from the north'], []]);
  });
});
describe('whose readings these are', () => {
  const now = Date.now(), edge = (twin: EdgeStatus['twin']): EdgeStatus => ({ mode: 'shadow', tick_at: now, setpoints: { heat_c: 20, cool_c: 24 }, twin }), room = (point: string, ...sent_by: string[]) => ({ point, kind: 'observation', twin: `${point}.temp_c`, sent_by }), link = { practice: false, raw: { session: 's', points: [room('a', 'me'), room('b'), { point: 'o', kind: 'observation', twin: 'weather.dry_bulb_c', sent_by: ['other'] }] } }, good = { ok: true, accepted: 3, session: 's', sender: 'me' };
  const here = (twin: EdgeStatus['twin'], l = link, e = edge(twin)) => fromHere(l, e, controlOf(e));
  it('calls them BACnet only when every room on the screen came from the edge service, in this session', () => {
    expect(here(good)).toBe(true);
    for (const no of [{ ok: true }, { ...good, sender: undefined }, { ...good, sender: 'other' }, { ...good, session: 'before' }, { ...good, ok: false }, null]) expect(here(no)).toBe(false);
    for (const points of [[], [room('a')], [room('a', 'me', 'other')], [room('a', '', 'me')], [room('a', 'me'), room('b', 'other')]]) expect(here(good, { ...link, raw: { session: 's', points } })).toBe(false); // somebody else sends too: nobody can tell whose value is shown
    expect(here(good, { ...link, practice: true })).toBe(false);
    expect(here(good, link, { ...edge(good), tick_at: now - 600000 })).toBe(false);
  });
});
describe('an order that waited', () => {
  afterEach(() => { vi.unstubAllGlobals(); });
  const serve = (answers: Record<string, unknown>) => {
    const asked: string[] = [];
    vi.stubGlobal('document', { querySelector: () => null });
    vi.stubGlobal('fetch', async (url: string, o?: RequestInit) => { asked.push(`${o?.method ?? 'GET'} ${url}`); return new Response(JSON.stringify(answers[url] ?? {}), { status: 200 }); });
    return asked;
  };
  const control = { heat_c: 20, cool_c: 24, held: false, writes: 'nothing' };
  it('goes only to the thermostat and the link that were on the screen', async () => {
    const asked = serve({ 'data/a/live': { control, raw: { session: 's' } } });
    expect([await hold('a', [20, 24], 'before'), await hold('a', null, null)]).toEqual(['refused', 'refused']);
    expect(asked.filter((x) => x.startsWith('POST'))).toEqual([]);
    expect(await hold('a', [20, 24], 's')).toBe('taken');
    expect(asked.at(-1)).toBe('POST data/a/hold');
  });
  it('goes nowhere when practice began or the thermostat is silent', async () => {
    for (const c of [null, { ...control, silent: true }]) {
      const asked = serve({ 'data/a/live': { control: c, raw: { session: 's' } } });
      expect(await hold('a', [20, 24], 's')).toBe('refused');
      expect(asked).toEqual(['GET data/a/live']);
    }
  });
  it('a curve has no model where the prediction was withheld', async () => {
    serve({ 'data/a/trend/z': { session: 's', rows: [{ target: 't', measured: 20, simulated: 19, warm: true, status: 'issued' }, { target: 'u', measured: 20, simulated: 9, warm: true, status: 'withheld' }] } });
    expect((await trend('a', 'z', 's'))!.map((r) => r.simulated)).toEqual([19, null]);
  });
  const curve = (session: string | null, measured: number) => ({ session, rows: [{ target: 't', measured, simulated: 19, warm: true, status: 'issued' }] });
  /** Every question waits until the test answers it, in any order. */
  const slow = () => {
    const open: ((doc: unknown) => Promise<void>)[] = [];
    vi.useFakeTimers();
    vi.stubGlobal('document', { querySelector: () => null });
    vi.stubGlobal('fetch', () => new Promise((done) => open.push(async (doc) => { done(new Response(JSON.stringify(doc), { status: 200 })); await vi.advanceTimersByTimeAsync(0); })));
    return open;
  };
  it('a curve of another link is never shown under this one, in either direction', async () => {
    for (const [mine, other] of [['measured', 'practice'], ['practice', 'measured'], ['measured', null]] as [string, string | null][]) {
      const open = slow(), seen: number[] = [], end = follow('a', 'z', mine, (r) => seen.push(r[0].measured!), 1000);
      await vi.advanceTimersByTimeAsync(0);
      await open[0](curve(mine, 20));
      await vi.advanceTimersByTimeAsync(1000); // the server has another link by now, and the page does not know it yet
      await open[1](curve(other, 99));
      expect(seen).toEqual([20]);
      end();
      vi.useRealTimers();
    }
  });
  it('an older curve never replaces a newer one, and none comes after the end', async () => {
    const open = slow(), seen: number[] = [], end = follow('a', 'z', 's', (r) => seen.push(r[0].measured!), 1000);
    await vi.advanceTimersByTimeAsync(2000);
    expect(open.length).toBe(3);
    await open[1](curve('s', 21));
    await open[0](curve('s', 20));
    expect(seen).toEqual([21]);
    end();
    await open[2](curve('s', 22));
    expect(seen).toEqual([21]);
    vi.useRealTimers();
  });
});
describe('a turned thermostat', () => {
  it('is only called unchanged when that is known', () => {
    const lost = { ok: false, unanswered: true }, no = { ok: false }, yes = { ok: true };
    expect([tookOf('me', yes, { id: 'me' }), tookOf('me', lost, { id: 'me' }), tookOf('me', no, { id: 'me' })]).toEqual(['taken', 'taken', 'taken']); // stored, whatever the answer said
    expect([tookOf('me', yes, { id: 'other' }), tookOf('me', no, { id: 'other' }), tookOf('me', lost, { id: 'other' }), tookOf('me', no, undefined)]).toEqual(['replaced', 'refused', 'unsure', 'unsure']);
  });
});
describe('the thermostat of the edge service', () => {
  const now = 1e12, status = { tick_at: now - 60000, mode: 'field', setpoints: { heat_c: 20, cool_c: 24, source: 'operator hold' }, enable: { on: true }, field_outputs: true, call: { heat: true, cool: false }, want: { heat: false, cool: false } };
  it('says that it switches relays only when all of it is on', () => {
    expect(controlOf(status, now)).toEqual({ heat_c: 20, cool_c: 24, held: true, silent: false, writes: 'relays', wants: status.want });
    for (const off of [{ mode: 'shadow' }, { enable: { on: false } }, { field_outputs: false }]) expect(controlOf({ ...status, ...off })?.writes).toBe('nothing');
    expect(controlOf({ ...status, mode: 'shadow' })?.wants).toEqual(status.call);
    expect([controlOf(status, now + 300000)?.silent, controlOf({ ...status, tick_at: undefined }, now)?.silent]).toEqual([true, true]);
    expect([controlOf(null), controlOf({ ...status, mode: 'bench' })]).toEqual([null, null]);
  });
  it('is not turned from a page outside of the platform', () => expect(holdHook([20, 24])).rejects.toThrow('no thermostat'));
});
describe('thermostat', () => {
  it('turns by one degree of the screen and keeps the setpoints apart', () => {
    const [low, high] = turn([20, 24], 0, 1, 'F');
    expect([Math.round(low * 1.8 + 32), high]).toEqual([69, 24]);
    const pushed = turn([23.5, 24], 0, 1, 'C');
    expect(pushed[1] - pushed[0]).toBeGreaterThan(1);
    expect(turn([20, 24], 1, -1, 'C')).toEqual([20, 23]);
    expect(turn([29.9, 32], 0, 1, 'C')[0]).toBe(30);
  });
  it('keeps numbers readable on every colour', () => expect([inkOn('#2f7fc1'), inkOn('#f1e9da')]).toEqual(['#ffffff', '#2b2a28']));
});
