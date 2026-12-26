import { describe, expect, it } from 'vitest';
import { batchSteps, cleanUrl, errorText, friendlyError, isDead, localhostTrap, phaseOf, progressOf, simClock, span } from './session';

const base = { offline: false, active: false, playing: false, action: null, error: false, finished: false } as const;
const info = (startS: number, simS: number) => ({ startS, simS, stepS: 300, steps: 0, fan: null });

describe('phase', () => {
  it('walks from not started to finished', () => {
    expect(phaseOf(base)).toBe('idle');
    expect(phaseOf({ ...base, action: 'start' })).toBe('starting');
    expect(phaseOf({ ...base, active: true })).toBe('ready');
    expect(phaseOf({ ...base, active: true, action: 'step' })).toBe('stepping');
    expect(phaseOf({ ...base, active: true, playing: true, action: 'step' })).toBe('running');
    expect(phaseOf({ ...base, active: true, finished: true })).toBe('finished');
    expect(phaseOf({ ...base, error: true })).toBe('error');
    expect(phaseOf({ ...base, offline: true })).toBe('offline');
  });
});

describe('run length', () => {
  it('groups small steps and stops exactly at the end', () => {
    expect(batchSteps(60, 24, 0)).toBe(15);
    expect(batchSteps(300, 24, 0)).toBe(3);
    expect(batchSteps(900, 24, 0)).toBe(1);
    expect(batchSteps(60, 1, 0)).toBe(5);
    expect(batchSteps(900, 1, 0)).toBe(1);
    expect(batchSteps(60, 1, 3480)).toBe(2);
    expect(batchSteps(60, 1, 3600)).toBe(0);
    expect(batchSteps(60, 'continuous', 1e6)).toBe(15);
  });
  it('gives percent for a fixed length and none for continuous', () => {
    expect(progressOf(info(1000, 1000 + 0.42 * 86400), 24)).toMatchObject({ percent: 42, finished: false });
    expect(progressOf(info(1000, 1000 + 3600), 1)).toMatchObject({ percent: 100, finished: true });
    expect(progressOf(info(1000, 4600), 'continuous')).toEqual({ elapsedS: 3600, percent: null, finished: false });
    expect(progressOf(null, 24)).toEqual({ elapsedS: 0, percent: 0, finished: false });
  });
  it('shows the BOPTEST clock', () => {
    expect(simClock(16 * 86400 + 900)).toBe('Jan 17 · 00:15');
    expect(simClock(null)).toBe('—');
    expect(span(11700)).toBe('3 h 15 min');
    expect(span(86400)).toBe('24 h');
  });
});

describe('address and errors', () => {
  it('cleans an address and spots the localhost trap', () => {
    expect(cleanUrl(' 192.168.1.50:5000/ ')).toBe('http://192.168.1.50:5000');
    expect(cleanUrl('ftp://x')).toBeNull();
    expect(cleanUrl('')).toBeNull();
    expect(localhostTrap('http://127.0.0.1:5000', '192.168.1.9')).toBe(true);
    expect(localhostTrap('http://127.0.0.1:5000', 'localhost')).toBe(false);
    expect(localhostTrap('http://192.168.1.50:5000', '192.168.1.9')).toBe(false);
  });
  it('turns hook failures into plain text', () => {
    expect(errorText({ ok: false, error: 'boom' })).toBe('boom');
    expect(friendlyError('the BOPTEST worker is busy with another test (still queued after 30 s) [request_id=1]')).toMatch(/Lesson 9 page/);
    expect(friendlyError('no BOPTEST session in hook instance x; action=start first')).toMatch(/Press Start/);
    expect(friendlyError('case profile: step_s must be a whole number [request_id=9]')).toBe('case profile: step_s must be a whole number');
    expect(isDead('BOPTEST POST advance/abc: HTTP 400 Invalid testid: abc')).toBe(true);
    expect(isDead('BOPTEST POST advance/abc: fetch failed')).toBe(true);
    expect(isDead('advance returned no finite model time')).toBe(true);
    expect(friendlyError('advance returned no finite model time')).toMatch(/two weeks/);
    expect(isDead('another BOPTEST action is still running (step)')).toBe(false);
  });
});
