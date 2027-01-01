/** Client of the EnergyPlus twin server. Plain HTTP and JSON, the same for every platform. */

import type { Score } from './identity';
import type { TwinProjectBundle } from './projectConfig';

export type Run = {
  run_id: string;
  status: 'created' | 'starting' | 'ready' | 'running' | 'stopping' | 'stopped' | 'failed' | 'lost';
  clock_mode: 'external' | 'realtime' | 'batch';
  step_index: number;
  step_seconds: number;
  sim_time_s: number;
  duration_s: number | null;
  model_time: string | null;
  progress_pct: number | null;
  eta_s: number | null;
  finished: boolean;
  step_ms: number | null;
  error_text: string | null;
  model_sha256?: string | null;
  controller_id?: string;
  control_owner?: string | null;
  controller?: { controller_id: string; label: string; runs_on: string; algorithm?: string; compose_profile?: string | null };
};
export type Sample = Record<string, number | null>;
export type TracePoint = { step: number; c: number };
type Metrics = { nmbe_pct: number; cvrmse_pct: number; pass: boolean };
type Limits = { nmbe_pct: number; cvrmse_pct: number };
export type WeatherInfo = { file: string; location: string; kind: string; source: string };
export type ControllerOption = {
  id: string;
  label: string;
  runs_on: string;
  algorithm: string;
  select_on: string;
  compose_profile: string | null;
};
export type HealthResponse = {
  ok: boolean;
  detail: string;
  weather?: WeatherInfo;
  viewer_controllers?: Record<string, { controller_id: string; label: string }>;
};
export type DemoResponse = {
  weather: WeatherInfo;
  controllers: ControllerOption[];
  viewer: {
    hosted_on: string;
    edge_app: string;
    available_on_twin_host: boolean;
    edge_page_thermostat: string;
    api_builtin_thermostat: string;
  };
};

export type Guideline14 = {
  score_of_active?: Score;
  same_model_as_live_twin: boolean;
  simulated_days: number;
  target: { kind: string; note: string };
  model: { name: string; engine_version: string; weather_file: string; method: string; idf_sha256: string; inputs: { infiltration_ach: number; lighting_w_per_m2: number } };
  model_id: string;
  monthly: Metrics & { limits: Limits; scored: boolean };
  hourly: { limits: Limits; scored: boolean; pass: boolean | null; note: string };
  baseline: Metrics;
  live_step_check: Metrics & { step_s: number; annual_kwh: number };
  fuel: { electricity: boolean; gas: boolean };
  annual: { bill_kwh: number; model_kwh: number; heating_kwh: number; cooling_kwh: number; fans_kwh: number };
  months: { month: number; bill_kwh: number; model_kwh: number; baseline_kwh: number; error_pct: number; heating_kwh: number; cooling_kwh: number; fans_kwh: number }[];
  holdout?: { scored: boolean; months: number[]; label?: string; nmbe_pct?: number; cvrmse_pct?: number; limits?: Limits; pass?: boolean; note?: string };
};

export const ACTIVE: Run['status'][] = ['created', 'starting', 'ready', 'running'];
export const isActive = (run: Run | null) => run !== null && ACTIVE.includes(run.status) && !run.finished;

/** Kept for this browser tab only, and never part of the bundle. Servers without tokens do not need it. */
const unsaved = new Map<string, string>(); // for a browser that blocks storage: the token then lasts until the page is reloaded
export function tokenOf(url: string): string {
  try {
    return sessionStorage.getItem(`twin_token ${url}`) ?? '';
  } catch {
    return unsaved.get(url) ?? '';
  }
}
export function saveToken(url: string, token: string) {
  try {
    if (token) sessionStorage.setItem(`twin_token ${url}`, token);
    else sessionStorage.removeItem(`twin_token ${url}`);
  } catch {
    unsaved.set(url, token);
  }
}

const RUN = { timeoutMs: 30000 };

export const newKey = () => `${Date.now()}-${Math.random().toString(36).slice(2)}`;

export class TwinServer {
  readonly url: string;
  readonly controlOwner: string;
  /** When this server last gave any answer, an error included. */
  answeredAt: number | null = null;
  constructor(url: string, controlOwner = '') {
    this.url = url;
    this.controlOwner = controlOwner;
  }

  private headers(mutating: boolean, key?: string): Record<string, string> | undefined {
    const token = tokenOf(this.url);
    const known: Record<string, string> = token ? { Authorization: `Bearer ${token}` } : {};
    if (!mutating) return token ? known : undefined;
    return {
      ...known,
      'Content-Type': 'application/json',
      'Idempotency-Key': key ?? newKey(),
      ...(this.controlOwner ? { 'X-Control-Owner': this.controlOwner } : {}),
    };
  }

  /** For the model and physics pages: any method, and time for a simulation. key: the same one makes a request that is sent again harmless. */
  request = <T>(path: string, options: { method?: string; body?: unknown; timeoutMs?: number; version?: string; key?: string } = {}) => this.call<T>(path, options.body, options);

  private async call<T>(path: string, body?: unknown, options: { method?: string; timeoutMs?: number; version?: string; key?: string } = {}): Promise<T> {
    let r: Response;
    try {
      r = await fetch(this.url + path, {
        method: options.method ?? (body === undefined ? 'GET' : 'POST'),
        cache: 'no-store',
        redirect: 'error', // an answer that leads elsewhere, for example back to the platform of this page, is not followed
        headers: { ...this.headers(body !== undefined || options.method === 'DELETE', options.key), ...(options.version ? { 'If-Match-Version': options.version } : {}) },
        body: body === undefined ? undefined : JSON.stringify(body),
        signal: AbortSignal.timeout(options.timeoutMs ?? 10000),
      });
    } catch (e) {
      const where = this.url || 'the twin server';
      const late = (e as Error).name === 'TimeoutError' && body !== undefined;
      throw Object.assign(new Error(late ? `No answer from ${where} in time. It may still finish the work.` : `No answer from ${where}`), { unanswered: true });
    }
    this.answeredAt = Date.now();
    const answer = await r.json().catch(() => ({}));
    if (!r.ok) {
      const text = typeof answer.detail === 'string' ? answer.detail : answer.error || `HTTP ${r.status}`;
      throw Object.assign(new Error(text), { status: r.status, report: answer.report, ...(r.status === 502 || r.status === 504 ? { unanswered: true } : {}) }); // a proxy may have lost the answer
    }
    return answer as T;
  }

  health = () => this.call<HealthResponse>('/health');
  demo = () => this.call<DemoResponse>('/api/demo');
  controllers = () => this.call<{ controllers: ControllerOption[]; default: string }>('/api/controllers');
  resetAll = () => this.call<{ stopped: string[] }>('/api/runs/reset', {});
  guideline14 = () => this.call<Guideline14>('/api/calibration/guideline14');
  projectConfig = (activeController?: string) => {
    const q = activeController ? `?active_controller=${encodeURIComponent(activeController)}` : '';
    return this.call<TwinProjectBundle>(`/api/config${q}`);
  };
  sourceText = async (sourceId: string) => {
    let r: Response;
    try {
      r = await fetch(`${this.url}/api/sources/${sourceId}`, { cache: 'no-store', headers: this.headers(false), signal: AbortSignal.timeout(15000) });
    } catch {
      throw new Error(`No answer from ${this.url || 'the twin server'}`);
    }
    if (!r.ok) {
      const answer = await r.json().catch(() => ({}));
      throw new Error(answer.detail || answer.error || `HTTP ${r.status}`);
    }
    return r.text();
  };
  /** Active runs that this browser started. */
  runsOf = async () => (this.controlOwner ? (await this.call<Run[]>('/api/runs?active=true&limit=100')).filter((r) => r.control_owner === this.controlOwner).map((r) => r.run_id) : []);
  run = (id: string) => this.call<Run>(`/api/runs/${id}`);
  // The server waits up to 15 s for an engine that starts and up to 10 s for one that ends, so these wait longer.
  create = (body: unknown) => this.call<Run>('/api/runs', body, RUN);
  write = (id: string, inputs: Sample) => this.call(`/api/runs/${id}/inputs`, { inputs }, RUN);
  stop = (id: string) => this.call(`/api/runs/${id}/stop`, {}, RUN);
  artifact = (modelId: string) => `${this.url}/api/models/${modelId}/artifact`;

  async sample(id: string): Promise<Sample> {
    const rows = await this.call<{ point_name: string; value: number | null }[]>(`/api/runs/${id}/values?source=engine`);
    return Object.fromEntries(rows.map((r) => [r.point_name, r.value]));
  }

  async trace(id: string): Promise<TracePoint[]> {
    const rows = await this.call<{ step_index: number; value: number }[]>(`/api/runs/${id}/values?source=engine&point=zone_temp_c&from=2000&limit=1500`);
    return rows.map((r) => ({ step: r.step_index, c: r.value }));
  }
}
