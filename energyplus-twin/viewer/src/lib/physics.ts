/** Types and pure helpers of the physics and model pages. No page state and no network here, so they are easy to test. */

export type Finding = { severity: 'error' | 'warning' | 'info'; code: string; message: string; recommendation?: string; section?: string; source?: string; line?: number | null; new?: boolean };
export type Value = string | number | null;
export type Instance = { name: string; declared: Value; value: Value; effective: Value; why: string | null; line: number; from: string };
export type Setting = {
  id: string; section: string; level: 'basic' | 'advanced'; name: string; object: string; field: string; idf_field: string; per: string | null;
  type: 'choice' | 'number' | 'integer'; choices: (string | number)[] | null; choice_help?: Record<string, string>; default: Value; units: string | null;
  low: number | null; high: number | null; low_exclusive: boolean; high_exclusive?: boolean; explanation: string; applies: string; companions: string[]; limitations: string; cost: string; numerics: string;
  source: string; editable: boolean; restart: boolean; in_model: boolean; declared?: Value; value?: Value; effective?: Value; why?: string | null; from?: string; instances?: Instance[];
};
export type Section = { id: string; title: string; summary: string; settings: Setting[]; findings: Finding[] };
export type Profile = {
  id: string; name: string; use: string; settings: Record<string, Value>; inputs: string[]; assumes: string[]; avoid: string[]; cost: string; validate: string[];
  usable: boolean; missing: string[]; changes: { id: string; from: Value; to: Value }[];
};
export type WeatherInput = { variable: string; weather_file: string | null; actuator: string[] | null; runtime: boolean; other: string | null; note: string };
export type ClockRow = Record<string, string>;
export type PhysicsDoc = {
  model_sha256: string; engine_version: string; matches_calibrated: boolean | null; score: import('./identity').Score | null; live_step_seconds: number; sections: Section[]; findings: Finding[];
  facts: { id: string; question: string; answer: unknown; evidence: string }[]; weather_inputs: WeatherInput[]; clocks: ClockRow[]; profiles: Profile[];
};
export type Change = { id: string; value: string | number; name?: string };
export type Preview = { changed: boolean; changes: { id: string; name: string | null; object: string; field: string; from: Value; to: Value; default: Value }[]; diff: string[]; before_sha256: string; findings: Finding[]; blocked: boolean; ends_calibration: boolean };
export type Spread = { max: number; mae: number; rmse: number; bias: number };
export type CaseRow = {
  name: string; state: 'done' | 'failed' | 'blocked'; error?: string; blocked: string[]; steps_per_hour?: number; energy_kwh?: Record<string, number>; hvac_starts?: number | null; runtime_s?: number;
  ms_per_simulated_minute?: number; memory_mb?: number | null; log?: { warning?: number; severe?: number };
  difference?: { energy: Record<string, { difference_pct: number | null }>; peak: Record<string, { difference_pct: number | null }>; zone_temperature_k: Record<string, Spread>; humidity_pct: Record<string, Spread>; supply_temperature_k: Record<string, Spread> };
};
export type Experiment = {
  id: string; kind: string; title: string; model_sha256: string; state: 'queued' | 'running' | 'done' | 'failed' | 'cancelled'; done: number; total: number; error: string | null; created_at: string; runtime_s?: number;
  period?: { start: number[]; days: number }; result: { reference: string; cases: CaseRow[]; note: string; autosized: string | null } | null;
};

export type Proof = { object: string; name: string | null; line: number | null; note: string };
export type Used = { declared: string | null; from: string; effective: string | null; basis: 'engine' | 'rule' };
export type Affected = { zone: string; surface: string | null; construction: string | null; layer: string | null; method?: string | null; room_air?: string | null; from: string; proof: Proof[] };
export type Question = { id: string; question: string; applies: boolean | null; valid: boolean | null; answer: string; affected: Affected[]; missing: string[]; refusal: string | null; alternatives: string[]; measurements: string[]; limits: string[]; uncertainty: string; cost: string; source: string };
export type Advice = {
  engine_evidence: boolean; questions: Question[];
  zones: { zone: string; room_air: Used & { missing: string[] }; zone_air: Used; airflow: { effective: string }; surfaces: { name: string; construction: string | null; storage_kj_m2k: number | null; conduction: Used; inside_convection: Used; outside_convection: Used }[] }[];
};
type Rule = { signal: string; operator: string; value: number };
export type Selection = {
  kind: 'fixed' | 'by_transition_height' | 'unknown'; height_m: number | null; at_boundary: string; if_missing: string;
  candidates: { variable: string; key: string; layer: string | null; use_when: Rule | null }[];
  depends_on: { variable: string; key: string; unit: string }[];
  when_mixed: (Rule & { variable: string; key: string }) | null;
};
export type SensorAnswer = { selection?: Selection; variable: string | null; key: string | null; comparable: string; why: string; missing: string[]; errors_to_expect: string[]; sensor_facts: Record<string, string> };

export const ANSWERS = '/api/model/physics/answers';
const AIR: [string, string, boolean][] = [['point', 'Point name', false], ['height_m', 'Height (m)', true], ['radiation', 'Shielded or exposed', false], ['time_constant_s', 'Response (s)', true], ['delay_s', 'Delay (s)', true]];
const DUCT: [string, string, boolean][] = [['point', 'Point name', false], ['node', 'EnergyPlus node', false], ['mixing', 'Single or averaging', false], ['time_constant_s', 'Response (s)', true], ['delay_s', 'Delay (s)', true]];
/** What to ask for each place: field, label, and whether it is a number. */
export const SENSOR_FIELDS: Record<string, [string, string, boolean][]> = { wall: AIR, pole: AIR, 'supply duct': DUCT, 'return duct': DUCT, surface: [AIR[0], ['surface', 'EnergyPlus surface', false], ...AIR.slice(2)] };

/** Empty fields are left out, so that the server names them as missing instead of reading them as zero. */
export function sensorPath(zone: string, told: Record<string, string>): string {
  const query = new URLSearchParams({ zone, location: told.location });
  for (const [key, , number] of SENSOR_FIELDS[told.location]) {
    const text = (told[key] ?? '').trim();
    if (text) query.set(key, number ? text.replace(',', '.') : text);
  }
  return `/api/model/physics/sensor?${query}`;
}

/** Unknown is a result of its own, never "no". */
export function verdict(q: Pick<Question, 'applies' | 'valid'>): { text: string; tone: 'good' | 'bad' | 'none' } {
  if (q.applies === null) return { text: 'Unknown', tone: 'none' };
  if (!q.applies) return { text: 'Not in this model', tone: 'none' };
  return q.valid ? { text: 'Complete', tone: 'good' } : { text: 'Incomplete', tone: 'bad' };
}

export const slot = (id: string, name?: string) => (name ? `${id}|${name}` : id);

/** Puts one change into the list. The value the model has already is no change. */
export function withChange(changes: Change[], next: Change, current: Value | undefined): Change[] {
  const rest = changes.filter((c) => slot(c.id, c.name) !== slot(next.id, next.name));
  return String(next.value).toLowerCase() === String(current ?? '').toLowerCase() ? rest : [...rest, next];
}

/** Text of a number field as a value, or a reason why it is none. */
export function readNumber(text: string, s: Pick<Setting, 'type' | 'low' | 'high' | 'low_exclusive' | 'high_exclusive'>): { value: number } | { error: string } {
  const value = Number(text.trim().replace(',', '.'));
  if (!text.trim() || !Number.isFinite(value)) return { error: 'Enter a number.' };
  if (s.type === 'integer' && !Number.isInteger(value)) return { error: 'Enter a whole number.' };
  if (s.low !== null && (value < s.low || (s.low_exclusive && value === s.low))) return { error: `Must be ${s.low_exclusive ? 'above' : 'at least'} ${s.low}.` };
  if (s.high !== null && (value > s.high || (s.high_exclusive && value === s.high))) return { error: `Must be ${s.high_exclusive ? 'below' : 'at most'} ${s.high}.` };
  return { value };
}

export const hasSlider = (s: Setting) => s.type !== 'choice' && s.low !== null && s.high !== null && s.high - s.low <= 100;

export function show(value: unknown, units?: string | null): string {
  if (value === null || value === undefined || value === '') return '–';
  if (Array.isArray(value)) return value.length ? value.map((v) => show(v)).join(', ') : 'none';
  if (typeof value === 'object') return Object.entries(value).map(([k, v]) => `${k.replaceAll('_', ' ')}: ${show(v)}`).join(' · ');
  return units ? `${value} ${units}` : String(value);
}

/** A signed percentage. Rounding must not leave a minus sign in front of zero. */
export function percent(v: number | null | undefined): string {
  if (v === null || v === undefined) return '–';
  const text = Math.abs(v).toFixed(2);
  return `${Number(text) === 0 ? '' : v > 0 ? '+' : '−'}${text} %`;
}

export const worst = (d: Record<string, Spread> | undefined, key: keyof Spread): number | null => {
  const all = Object.values(d ?? {}).map((s) => Math.abs(s[key]));
  return all.length ? Math.max(...all) : null;
};

/** Rows of the two bar columns: how different, and how much computing time. */
export const bars = (cases: CaseRow[]) =>
  cases.filter((c) => c.state === 'done').map((c) => ({ name: c.name, difference: worst(c.difference?.zone_temperature_k, 'rmse') ?? 0, seconds: c.runtime_s ?? 0 }));

export const short = (sha: string | null | undefined) => (sha ?? '').slice(0, 12);

/** The rule by which one of several outputs stands for a sensor, a sentence for each. Empty when one output always does. */
export function selectionText(s: Selection | undefined): string[] {
  if (!s || s.kind === 'fixed' || !s.candidates.length) return [];
  if (s.kind === 'unknown') return [`Possible, but nothing decides between them: ${s.candidates.map((c) => c.variable).join('; ')}.`];
  const when = (r: Rule) => `${r.signal} ${r.operator === '==' ? 'is' : r.operator} ${r.value}`;
  return [
    ...(s.when_mixed ? [`${s.when_mixed.variable}, while ${when(s.when_mixed)}.`] : []),
    ...s.candidates.map((c) => `${c.variable}, ${s.when_mixed ? 'otherwise ' : ''}while ${c.use_when ? when(c.use_when) : 'it applies'}.`),
    `Unknown at the border and when a value is missing. Record in every step: ${s.depends_on.map((d) => d.variable).join(' and ')}.`,
  ];
}
