/** Plain-language session state, run length, clock and error texts. No React here, so all of it is tested. */

export type Duration = 1 | 24 | 'continuous'; // simulated hours
export const DURATIONS: { value: Duration; label: string }[] = [
  { value: 1, label: '1 h' },
  { value: 24, label: '24 h' },
  { value: 'continuous', label: 'Continuous' },
];
export const STEPS_S: { value: number; label: string }[] = [
  { value: 60, label: '1 min' },
  { value: 300, label: '5 min' },
  { value: 900, label: '15 min' },
];

export type FanState = {
  supported: boolean;
  command?: 'auto' | 'on';
  on?: boolean | null;
  override_active?: boolean | null;
  power_w?: number | null;
};

/** What the hook (or Flask) says about its own session. Times are BOPTEST seconds since 1 January. */
export type SessionInfo = { startS: number | null; simS: number | null; stepS: number; steps: number; fan: FanState | null };

export type Phase = 'offline' | 'idle' | 'starting' | 'ready' | 'stepping' | 'running' | 'finished' | 'stopping' | 'error';

export function phaseOf(s: {
  offline: boolean;
  active: boolean;
  playing: boolean;
  action: 'start' | 'step' | 'stop' | null;
  error: boolean;
  finished: boolean;
}): Phase {
  if (s.action === 'start') return 'starting';
  if (s.action === 'stop') return 'stopping';
  if (s.offline) return 'offline';
  if (s.playing && s.active) return 'running';
  if (s.action === 'step') return 'stepping';
  if (s.error) return 'error';
  if (!s.active) return 'idle';
  return s.finished ? 'finished' : 'ready';
}

/** Steps sent in one request while playing: 15 simulated minutes per screen update, 5 in a one-hour run. */
export function batchSteps(stepS: number, duration: Duration, elapsedS: number): number {
  const wanted = Math.max(1, Math.round((duration === 1 ? 300 : 900) / stepS));
  if (duration === 'continuous') return wanted;
  const left = Math.ceil((duration * 3600 - elapsedS) / stepS - 1e-6);
  return Math.max(0, Math.min(wanted, left));
}

export type Progress = { elapsedS: number; percent: number | null; finished: boolean };

export function progressOf(info: SessionInfo | null, duration: Duration): Progress {
  const elapsedS = info && info.startS !== null && info.simS !== null ? Math.max(0, info.simS - info.startS) : 0;
  if (duration === 'continuous') return { elapsedS, percent: null, finished: false };
  const share = elapsedS / (duration * 3600);
  return { elapsedS, percent: Math.min(100, Math.floor(share * 100 + 1e-6)), finished: share >= 1 - 1e-9 };
}

const two = (n: number) => String(n).padStart(2, '0');

/** BOPTEST time as a calendar clock. 2023 is just a year without 29 February. */
export function simClock(timeS: number | null): string {
  if (timeS === null || !Number.isFinite(timeS)) return '—';
  const d = new Date(Date.UTC(2023, 0, 1) + Math.round(timeS) * 1000);
  const month = d.toLocaleString('en-US', { month: 'short', timeZone: 'UTC' });
  return `${month} ${d.getUTCDate()} · ${two(d.getUTCHours())}:${two(d.getUTCMinutes())}`;
}

export function span(seconds: number): string {
  const m = Math.round(seconds / 60);
  const h = Math.floor(m / 60);
  return h ? (m % 60 ? `${h} h ${m % 60} min` : `${h} h`) : `${m} min`;
}

export function wallTime(ms: number): string {
  const s = Math.round(ms / 1000);
  return s < 90 ? `${s} s` : `${Math.round(s / 60)} min`;
}

/** Trim, add http:// when it is missing, drop the trailing slash. Null when it cannot be a server address. */
export function cleanUrl(text: string): string | null {
  const t = text.trim();
  if (!t) return null;
  try {
    const u = new URL(/^[a-z]+:\/\//i.test(t) ? t : `http://${t}`);
    return /^https?:$/.test(u.protocol) && u.hostname ? `${u.origin}${u.pathname}`.replace(/\/+$/, '') : null;
  } catch {
    return null;
  }
}

/** The hook runs on the Normal Framework box, so "localhost" there is not the PC in front of you. */
export function localhostTrap(url: string | null, pageHost: string): boolean {
  if (!url) return false;
  const local = /^(localhost|127\.|\[?::1)/;
  return local.test(new URL(url).hostname) && !local.test(pageHost);
}

/** Text of a failed hook run, whatever shape it came in. */
export function errorText(x: unknown): string {
  if (x instanceof Error) return x.message;
  if (x && typeof x === 'object') {
    const o = x as { error?: unknown; message?: unknown };
    if (o.error || o.message) return errorText(o.error || o.message);
    return JSON.stringify(x);
  }
  return String(x ?? 'no answer');
}

/** The session is gone or unusable, so only Start helps. */
export const isDead = (text: string) =>
  /no BOPTEST session|no finite model time|invalid testid|testid not valid|can not be advanced|advance\/\S+: (?!HTTP 4)/i.test(text);

export function friendlyError(raw: string, url?: string | null): string {
  const text = raw.replace(/\s*\[request_id=[^\]]*\]/g, '').replace(/^Error:\s*/, '');
  if (/worker is busy|still queued/i.test(text)) {
    return 'BOPTEST is busy with another simulation, often the Lesson 9 page. Press Stop there, then Start here.';
  }
  if (/no BOPTEST session|invalid testid|testid not valid/i.test(text)) {
    return 'This simulation has ended (BOPTEST closes one after 15 minutes without a step). Press Start for a new one.';
  }
  if (/no finite model time/i.test(text)) return 'The two weeks of weather in this BOPTEST scenario are over. Press Start for a new run.';
  if (/BOPTEST GET version/i.test(text)) return `Normal Framework cannot reach BOPTEST at ${url || 'that address'}. (${text})`;
  if (text === 'timeout') return 'No answer from Normal Framework in time. The action may still be running there.';
  if (/^(TypeError: )?(Failed to fetch|NetworkError)/i.test(text)) return 'No connection to the server of this page.';
  return text;
}
