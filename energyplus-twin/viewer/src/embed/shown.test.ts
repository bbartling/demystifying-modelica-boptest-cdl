import { describe, expect, it } from 'vitest';
import { loadLatest, noReadings, shownOf, withModel, withSignals, type Readings } from './shown';
import type { ModelOfSignals } from './types';

const house = (version_id: string, revision: number | null = null): ModelOfSignals => ({ version_id, revision, drawing: { kind: 'bundled_house' } });
const other: ModelOfSignals = { version_id: 'office', revision: 2, drawing: { kind: null } };
const seen = (r: Readings<string>, own = false) => shownOf(r, own).signals;
const start = (model: ModelOfSignals | null = null) => withModel(noReadings<string>(), model);

describe('which readings are on the drawing', () => {
  it('shows nothing on the house while the model is unknown', () => {
    const r = withSignals(start(), 'a');
    expect(seen(r)).toBeNull();
    expect(shownOf(r, false).note).toContain('no values are shown');
  });
  it('drops the readings of another building when the model becomes unknown, then the house', () => {
    let r = withSignals(start(other), 'office values');
    expect(seen(r)).toBeNull();
    expect(shownOf(r, false).note).toContain('office');
    r = withModel(r, null);
    expect(seen(r)).toBeNull();
    r = withModel(r, house('h'));
    expect(seen(r)).toBeNull();
    expect(seen(withSignals(r, 'house values'))).toBe('house values');
  });
  it('drops the readings of the house when another model comes', () => {
    let r = withSignals(start(house('h1')), 'h1 values');
    expect(seen(r)).toBe('h1 values');
    r = withModel(r, house('h2'));
    expect(seen(r)).toBeNull();
    r = withSignals(r, 'h2 values');
    expect(seen(withModel(r, other))).toBeNull();
    expect(seen(withModel(withModel(r, other), house('h2')))).toBeNull();
  });
  it('treats another publication of the same text as another model', () => {
    const r = withSignals(start(house('h', 1)), 'first');
    expect(seen(withModel(r, house('h', 2)))).toBeNull();
    expect(seen(withSignals(withModel(r, house('h', 2)), 'late', { version_id: 'h', revision: 1 }))).toBeNull();
  });
  it('keeps the readings when the same model is set again', () => {
    const r = withSignals(start(house('h', 1)), 'a');
    expect(seen(withModel(r, house('h', 1)))).toBe('a');
  });
  it('forgets unnamed readings that came before the model', () => {
    expect(seen(withModel(withSignals(start(), 'a'), house('h')))).toBeNull();
  });
  it('holds named readings until exactly their model comes', () => {
    let r = withSignals(start(house('h1')), 'h1 values');
    r = withSignals(r, 'h2 values', { version_id: 'h2', revision: 2 });
    expect(seen(r)).toBe('h1 values');
    expect(seen(withModel(r, house('h3', 3)))).toBeNull();
    expect(seen(withModel(r, house('h2', 7)))).toBeNull();
    expect(seen(withModel(r, house('h2')))).toBeNull();
    expect(seen(withModel(r, house('h2', 2)))).toBe('h2 values');
    expect(seen(withModel(withModel(withModel(r, null), house('h3')), house('h2', 2)))).toBe('h2 values');
  });
  it('shows named readings that came while the model was unknown', () => {
    const r = withSignals(start(), 'a', { version_id: 'h' });
    expect(seen(r)).toBeNull();
    expect(seen(withModel(r, house('h', 4)))).toBe('a');
  });
  it('never shows late readings of an old model, also not when it returns', () => {
    let r = withModel(withSignals(start(house('h1', 1)), 'a', { version_id: 'h1', revision: 1 }), house('h2', 2));
    r = withSignals(r, 'h2 values', { version_id: 'h2' });
    r = withSignals(r, 'late', { version_id: 'h1', revision: 1 });
    expect(seen(r)).toBe('h2 values');
    expect(seen(withModel(r, house('h1', 1)))).toBeNull();
    expect(seen(withModel(r, house('h1', 3)))).toBeNull();
  });
  it('leaves a host drawing to the host, but drops values when the model changes', () => {
    let r = withSignals(start(), 'a');
    expect(seen(r, true)).toBe('a');
    r = withModel(r, other);
    expect(seen(r, true)).toBeNull();
    r = withSignals(r, 'office values');
    expect(seen(r, true)).toBe('office values');
    expect(shownOf(r, true).note).toBe('');
    expect(seen(withModel(r, null), true)).toBeNull();
    expect(seen(withModel(r, house('h')), true)).toBeNull();
  });
});

const later = () => {
  let resolve!: (v: string) => void;
  let reject!: (e: Error) => void;
  const promise = new Promise<string>((a, b) => { resolve = a; reject = b; });
  return { promise, resolve, reject };
};
it('notices when the page changes its own model object', () => {
  const mine = { version_id: 'a', revision: 1, drawing: { kind: 'bundled_house' as const } };
  const before = withSignals(withModel(noReadings<number>(), mine), 35);
  mine.version_id = 'b';
  expect(withModel(before, mine).signals).toBeNull();
});

const collect = () => {
  const got: string[] = [];
  return { got, done: (v: string) => got.push(v), failed: (why: string) => got.push(`failed: ${why}`) };
};

describe('loading the drawing', () => {
  it('passes on the result and says why it failed', async () => {
    const c = collect();
    loadLatest(async () => 'geometry', c.done, c.failed);
    loadLatest(async () => { throw new Error('geometry.json unavailable'); }, c.done, c.failed);
    await new Promise((r) => setTimeout(r));
    expect(c.got).toEqual(['geometry', 'failed: geometry.json unavailable']);
  });
  it('ignores what arrives after the address changed or the viewer is gone', async () => {
    const c = collect();
    const old = later();
    const next = later();
    const gone = later();
    loadLatest(() => old.promise, c.done, c.failed)();
    loadLatest(() => next.promise, c.done, c.failed);
    const cancel = loadLatest(() => gone.promise, c.done, c.failed);
    cancel();
    next.resolve('new');
    old.resolve('old');
    gone.reject(new Error('too late'));
    await new Promise((r) => setTimeout(r));
    expect(c.got).toEqual(['new']);
  });
});
