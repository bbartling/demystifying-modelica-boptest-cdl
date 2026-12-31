/** Zones side by side: types of the server and everything that decides a colour, a pattern or a number on the screen. */

import type { GeometryAnswer } from './geometryModel';
import type { UnitMode } from './units';

export type State = 'ok' | 'stale' | 'imputed' | 'missing' | 'bad' | 'out_of_range' | 'unmapped' | 'unavailable';
export type Errors = { bias: number; rmse: number } | null;
export type Score = { minutes: number; scored: number; coverage: number | null; /** Minutes that were not compared, by reason. Older saved files have none. */ not_scored?: Record<string, number>; corrected: Errors; simulated: Errors; nothing_changes: Errors };
export type ZoneRow = {
  id: string; name: string; point: string | null; sensor: 'ok' | 'unmapped' | 'unavailable'; why: string | null;
  measured: (number | null)[]; simulated: (number | null)[]; corrected: (number | null)[]; residual: (number | null)[]; state: State[]; prediction: ('issued' | 'withheld' | 'none')[]; age_s: (number | null)[]; mode: string[]; not_scored?: string[];
  late: number[]; corrected_later: number[]; states: Partial<Record<State, number>>; score: { all: Score; modes: Record<string, Score> } | null;
};
export type Equipment = { zone: string; note: string; commands: { point: string; twin: string; unit: string | null; requested: (number | null)[]; used_by_model: (number | null)[]; held_in_model: (number | null)[] }[]; responses: { point: string; twin: string; unit: string | null; kind: string; measured: (number | null)[]; simulated: (number | null)[] }[] };
export type Comparison = {
  format: 'twin-zone-comparison/v1'; id: string; mode: 'simulation' | 'replay' | 'live'; mode_text: string; origin: 'synthetic' | 'recorded' | null; claim: string | null; tz: string | null; sign: string; warning: string; states: Record<State, string>;
  model: { sha256: string; version_id?: string | null }; minutes: { k: number; issue_at: string | null; target: string; local: string; status: string }[]; first: number; total: number; zones: ZoneRow[]; equipment?: Equipment;
  policy?: { alignment: string; revision: string; fair: string; not_scored: Record<string, string>; warm_after_minutes?: number; provisional_minutes?: number; old_reading_shown_minutes?: number };
  setup?: string | null; setup_is_current?: boolean; overlapping?: number; other_setups?: { setup: string | null; minutes: number; first_target: string; last_target: string; model?: { sha256: string } | null }[];
};
/** What happened to the minutes that are in no score, most first. Words come from the server. */
export function lostWords(score: Score | null | undefined, doc: Pick<Comparison, 'policy'>): string {
  const rows = Object.entries(score?.not_scored ?? {}).sort((a, b) => b[1] - a[1]);
  return rows.map(([why, n]) => `${n} min: ${doc.policy?.not_scored[why] ?? why}`).join('. ');
}
/** The state of a live score in one line, before anybody reads a number of it. */
export function verdictOf(doc: Comparison): string {
  if (doc.mode !== 'live') return '';
  const all = doc.zones.map((z) => z.score?.all).filter((x): x is Score => !!x), scored = all.reduce((n, x) => n + x.scored, 0);
  const why = (key: string) => Math.max(0, ...all.map((x) => x.not_scored?.[key] ?? 0));
  if (!scored) return why('warming') ? `No accuracy yet: EnergyPlus is still warming up (${doc.policy?.warm_after_minutes ?? 720} minutes). Differences are shown and not scored.` : 'No accuracy yet: no minute could be scored.';
  return why('provisional') ? `The newest ${why('provisional')} minutes are provisional and not in the scores.` : '';
}

export type Shape = GeometryAnswer;
export type Pack = { format: 'twin-comparison-file/v1'; saved_at: string; comparison: Comparison; geometry: Shape };

export const PANELS = ['measured', 'simulated', 'corrected', 'residual'] as const;
export type Panel = (typeof PANELS)[number];

/** Drawn over the colour, so that no state is told by colour alone. The numbers are those of the shader. */
export const PATTERN: Record<State | 'withheld' | 'none', number> = { ok: 0, stale: 1, imputed: 2, out_of_range: 3, bad: 4, missing: 5, unmapped: 6, unavailable: 7, withheld: 8, none: 5 };
export const STATE_NAME: Record<State | 'withheld' | 'none', string> = {
  ok: 'Reading', stale: 'Old reading', imputed: 'Filled in', out_of_range: 'Out of range', bad: 'Refused by the source', missing: 'No reading', unmapped: 'No sensor assigned', unavailable: 'Not in this model', withheld: 'Prediction withheld', none: 'No value',
};

export type Cell = { value: number | null; state: State | 'withheld' | 'none' };

/** What one panel shows for one zone and minute. A difference exists only for an ordinary reading and an issued prediction. */
export function cell(z: ZoneRow, i: number, panel: Panel): Cell {
  if (panel === 'measured') return { value: z.measured[i] ?? null, state: z.state[i] ?? 'none' };
  if (panel === 'simulated') return { value: z.simulated[i] ?? null, state: z.simulated[i] == null ? 'none' : 'ok' };
  if (panel === 'corrected') return { value: z.corrected[i] ?? null, state: z.prediction[i] === 'issued' ? 'ok' : z.prediction[i] === 'withheld' ? 'withheld' : 'none' };
  if (z.residual[i] != null) return { value: z.residual[i], state: 'ok' };
  return { value: null, state: z.state[i] !== 'ok' ? (z.state[i] ?? 'none') : z.prediction[i] === 'withheld' ? 'withheld' : 'none' };
}

/** One temperature scale for three panels and one around zero for the fourth, over all minutes, so that a colour never changes its meaning while time runs. */
export function scales(zones: ZoneRow[]): { temperature: [number, number]; residual: number } {
  let low = Infinity, high = -Infinity, most = 0;
  for (const z of zones) {
    z.state.forEach((s, i) => {
      for (const v of [s === 'ok' ? z.measured[i] : null, z.simulated[i], z.corrected[i]]) if (v != null) { low = Math.min(low, v); high = Math.max(high, v); }
      most = Math.max(most, Math.abs(z.residual[i] ?? 0));
    });
  }
  if (low > high) [low, high] = [18, 26];
  return { temperature: [Math.floor(low * 2) / 2, Math.max(Math.floor(low * 2) / 2 + 1, Math.ceil(high * 2) / 2)], residual: Math.max(0.5, Math.ceil(most * 2) / 2) };
}

const HEAT = ['#cce3fd', '#84b9f3', '#338ced', '#1b64be', '#0e3d7e'];
const COLD_SIDE = ['#1b64be', '#84b9f3'], WARM_SIDE = ['#f0a3a3', '#b02f2f'];
const rgb = (hex: string) => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16));
function between(stops: string[], t: number): string {
  const at = Math.min(1, Math.max(0, t)) * (stops.length - 1), i = Math.min(stops.length - 2, Math.floor(at));
  const a = rgb(stops[i]), b = rgb(stops[i + 1]);
  return `#${a.map((v, n) => Math.round(v + (b[n] - v) * (at - i)).toString(16).padStart(2, '0')).join('')}`;
}
export const NEUTRAL = '#d9d9d9', NOTHING = '#8d949c';
export const temperatureColor = (v: number, [low, high]: [number, number]) => between(HEAT, (v - low) / (high - low));
/** Red: warmer than predicted. Blue: colder. Grey in the middle. */
export const residualColor = (v: number, most: number) => (v < 0 ? between([NEUTRAL, COLD_SIDE[1], COLD_SIDE[0]], -v / most) : between([NEUTRAL, WARM_SIDE[0], WARM_SIDE[1]], v / most));
export function paint(c: Cell, panel: Panel, s: ReturnType<typeof scales>): { color: string; pattern: number } {
  const bare = c.value == null || c.state === 'out_of_range' || c.state === 'bad'; // such a value would only lie at the end of the scale
  return { color: bare ? NOTHING : panel === 'residual' ? residualColor(c.value!, s.residual) : temperatureColor(c.value!, s.temperature), pattern: PATTERN[c.state] };
}

export const ramp = (panel: Panel, s: ReturnType<typeof scales>, n = 9) => Array.from({ length: n }, (_, i) => {
  const t = i / (n - 1);
  return panel === 'residual' ? residualColor((2 * t - 1) * s.residual, s.residual) : between(HEAT, t);
});

/** A temperature has an offset between the units, a difference has none. */
export const degrees = (v: number | null | undefined, mode: UnitMode, digits = 1) => (v == null ? '—' : `${(mode === 'F' ? v * 1.8 + 32 : v).toFixed(digits)} °${mode}`);
export function difference(v: number | null | undefined, mode: UnitMode, digits = 2): string {
  if (v == null) return '—';
  const text = (mode === 'F' ? v * 1.8 : v).toFixed(digits), zero = Number(text) === 0; // no sign on a rounded zero
  return `${zero ? text.replace('-', '') : v > 0 ? `+${text}` : text} ${mode === 'F' ? '°F' : 'K'}`;
}
export const spread = (v: number | null | undefined, mode: UnitMode) => (v == null ? '—' : difference(Math.abs(v), mode).replace('+', ''));

/** 2026-11-01T01:30-05:00 as the building's clock shows it, with the offset, because one hour comes twice in autumn. */
export const localText = (local: string) => `${local.slice(0, 10)} ${local.slice(11, 16)} (UTC${local.slice(16) === '+00:00' ? '' : local.slice(16)})`;

export const modesOf = (zones: ZoneRow[]) => [...new Set(zones.flatMap((z) => Object.keys(z.score?.modes ?? {})))].sort();
export const isPack = (d: unknown): d is Pack => {
  const p = d as Partial<Pack> | null;
  return !!p && p.format === 'twin-comparison-file/v1' && p.comparison?.format === 'twin-zone-comparison/v1' && Array.isArray(p.comparison.zones) && Array.isArray(p.comparison.minutes) && Array.isArray(p.geometry?.surfaces) && Array.isArray(p.geometry?.zones)
    && p.comparison.zones.every((z) => [z.measured, z.simulated, z.corrected, z.residual, z.state, z.prediction].every((c) => Array.isArray(c) && c.length === p.comparison!.minutes.length));
};
