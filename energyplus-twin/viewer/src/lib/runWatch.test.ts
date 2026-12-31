import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { isHeld, KEY, RunWatch, type WatchState } from './runWatch';
import { TwinServer, type Run } from './twinServer';

const ID = '11111111-1111-4111-8111-111111111111';
const doc = (more: Partial<Run> = {}) => ({ run_id: ID, status: 'running', step_index: 1, finished: false, ...more }) as Run;
const down = () => Promise.reject(new Error('No answer from the twin server'));
const status = (n: number) => Promise.reject(Object.assign(new Error(`HTTP ${n}`), { status: n }));

function setup(url = 'http://a') {
  const box = new Map<string, string>();
  const store = { getItem: (k: string) => box.get(k) ?? null, setItem: (k: string, v: string) => void box.set(k, v), removeItem: (k: string) => void box.delete(k) };
  const server = { url, run: vi.fn(() => Promise.resolve(doc())), sample: vi.fn(() => Promise.resolve({ zone_temp_c: 21 } as Record<string, number | null>)), runsOf: vi.fn(() => Promise.resolve([] as string[])) };
  const seen: WatchState[] = [];
  const make = () => new RunWatch(server, store, (s) => void seen.push(s));
  return { server, seen, make, w: make(), kept: () => JSON.parse(box.get(KEY) ?? 'null'), box };
}
const pass = (ms: number) => vi.advanceTimersByTimeAsync(ms);

describe('the run of this page', () => {
  beforeEach(() => void vi.useFakeTimers());
  afterEach(() => void vi.useRealTimers());

  it('is stored before it was read once, and offers no other start', async () => {
    const t = setup();
    let answer = (_: Run) => {};
    t.server.run.mockImplementation(() => new Promise((r) => { answer = r; }));
    t.w.begin('fast');
    expect(t.kept()).toEqual({ url: 'http://a', id: null, clock: 'fast' });
    t.w.started(ID);
    expect([t.kept().id, t.w.state.phase, isHeld(t.w.state)]).toEqual([ID, 'pending', true]);
    await pass(60000);
    expect([t.server.run.mock.calls.length, t.w.state.phase]).toEqual([1, 'pending']); // no reads pile up
    answer(doc());
    await pass(0);
    expect([t.w.state.phase, t.w.state.sample]).toEqual(['known', { zone_temp_c: 21 }]);
  });

  it('survives failed reads and refused tokens, and is read in the end', async () => {
    for (const fail of [down, () => status(500), () => status(401), () => status(503)]) {
      const t = setup();
      t.server.run.mockImplementation(fail);
      t.w.begin('live');
      t.w.started(ID);
      await pass(20000);
      expect([t.kept().id, t.w.state.phase, isHeld(t.w.state), t.w.state.failed > 2]).toEqual([ID, 'pending', true, true]);
      t.server.run.mockImplementation(() => Promise.resolve(doc()));
      await pass(5000);
      expect([t.w.state.phase, t.w.state.failed, t.w.state.error]).toEqual(['known', 0, '']);
      t.w.close();
    }
  });

  it('survives a reload whose first reads fail', async () => {
    const t = setup();
    t.server.run.mockImplementation(down);
    t.w.begin('fast');
    t.w.started(ID);
    t.w.close();
    const after = t.make();
    after.restore();
    await pass(2500);
    expect([t.kept().id, after.state.phase, after.state.clock]).toEqual([ID, 'pending', 'fast']);
    t.server.run.mockImplementation(() => Promise.resolve(doc()));
    await pass(5000);
    expect(after.state.phase).toBe('known');
  });

  it('is forgotten when the server knows no such run, or says that it is over', async () => {
    for (const [answer, phase] of [[() => status(404), 'gone'], [() => Promise.resolve(doc({ status: 'stopped' })), 'known'], [() => Promise.resolve(doc({ finished: true })), 'known'], [() => Promise.resolve(doc({ status: 'failed' })), 'known']] as const) {
      const t = setup();
      t.server.run.mockImplementation(answer);
      t.w.started(ID);
      await pass(0);
      expect([t.kept(), t.w.state.phase, isHeld(t.w.state)]).toEqual([null, phase, false]);
      await pass(60000);
      expect(t.server.run.mock.calls.length).toBe(1);
    }
  });

  it('can be stopped before it was read, and is kept until a read says so', async () => {
    const t = setup();
    t.server.run.mockImplementation(down);
    t.w.started(ID);
    await pass(0);
    const sent = vi.fn(() => Promise.resolve());
    await t.w.stop(sent);
    expect([sent.mock.calls, t.kept().id, t.w.state.stopping]).toEqual([[[ID]], ID, true]);
    t.server.run.mockImplementation(() => Promise.resolve(doc({ status: 'stopping' })));
    await pass(6000);
    expect([t.kept().id, isHeld(t.w.state)]).toEqual([ID, true]);
    t.server.run.mockImplementation(() => Promise.resolve(doc({ status: 'stopped' })));
    await pass(1000);
    expect([t.kept(), t.w.state.stopping, isHeld(t.w.state)]).toEqual([null, false, false]);
  });

  it('is kept when the stop fails', async () => {
    const t = setup();
    t.w.started(ID);
    await pass(0);
    await expect(t.w.stop(down)).rejects.toThrow('No answer');
    expect([t.kept().id, t.w.state.stopping, isHeld(t.w.state)]).toEqual([ID, false, true]);
  });

  it('is looked for after a start without an answer, also after a reload, and never taken over by itself', async () => {
    const t = setup();
    t.w.begin('live');
    t.w.lost();
    await pass(0);
    expect([t.w.state.phase, t.w.state.found, isHeld(t.w.state)]).toEqual(['lost', [], true]);
    t.w.close();
    const after = t.make();
    t.server.runsOf.mockImplementation(() => Promise.resolve([ID]));
    after.restore();
    await pass(0);
    expect([after.state.phase, after.state.found, after.state.id]).toEqual(['lost', [ID], null]);
    after.follow(ID);
    await pass(0);
    expect([after.state.phase, t.kept().id]).toEqual(['known', ID]);
    after.close();
    t.w.lost();
    t.w.giveUp();
    expect([t.kept(), isHeld(t.w.state)]).toEqual([null, false]);
  });

  it('shows a run whose values can not be read, and ignores answers for an older one', async () => {
    const t = setup();
    t.server.sample.mockImplementation(down as never);
    t.w.started(ID);
    await pass(0);
    expect([t.w.state.phase, t.w.state.sample]).toEqual(['known', null]);
    let late = (_: Run) => {};
    t.server.run.mockImplementationOnce(() => new Promise((r) => { late = r; }));
    await pass(1000);
    t.w.started('22222222-2222-4222-8222-222222222222');
    late(doc({ status: 'stopped' }));
    await pass(0);
    expect([t.kept().id[0], t.w.state.run?.status]).toEqual(['2', 'running']);
    t.w.close();
  });

  it('of another server is left alone', () => {
    const t = setup();
    t.box.set(KEY, JSON.stringify({ url: 'http://b', id: ID, clock: 'live' }));
    t.w.restore();
    expect([t.w.state.phase, t.kept().id]).toEqual(['none', ID]);
  });
});

describe('a request without an answer', () => {
  afterEach(() => void vi.unstubAllGlobals());
  it('is told apart from a refusal', async () => {
    const s = new TwinServer('http://a', 'me');
    vi.stubGlobal('fetch', () => Promise.reject(new TypeError('failed')));
    await expect(s.create({})).rejects.toMatchObject({ unanswered: true });
    vi.stubGlobal('fetch', () => Promise.resolve(new Response('{"error":"busy"}', { status: 409 })));
    await expect(s.create({})).rejects.not.toHaveProperty('unanswered');
    vi.stubGlobal('fetch', () => Promise.resolve(new Response('bad gateway', { status: 502 })));
    await expect(s.create({})).rejects.toMatchObject({ unanswered: true });
  });
  it('is looked for by the name of this browser', async () => {
    vi.stubGlobal('fetch', () => Promise.resolve(new Response(JSON.stringify([{ run_id: 'x', control_owner: 'me' }, { run_id: 'y', control_owner: 'you' }, { run_id: 'z', control_owner: null }]))));
    expect(await new TwinServer('http://a', 'me').runsOf()).toEqual(['x']);
    expect(await new TwinServer('http://a').runsOf()).toEqual([]);
  });
});
