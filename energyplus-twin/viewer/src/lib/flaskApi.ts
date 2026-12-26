import type { SessionInfo } from './session';
import { fromLiveMsg, type TwinSignals, emptySignals } from './liveTypes';

export type FlaskStatus = {
  status: string;
  mode?: string;
  latest?: { zone_C: number; outdoor_C: number; hp_power_W: number; clock: string; time_s?: number };
  heat_sp_c?: number;
  cdl_heating?: boolean | null;
  steps?: number;
  step_s?: number;
  error?: string | null;
};

export async function flaskCommand(body: Record<string, unknown>): Promise<FlaskStatus> {
  const r = await fetch('api/boptest/command', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  if (!r.ok) {
    const why = (await r.text()).match(/<p>([^<]*)<\/p>/)?.[1];
    throw new Error(why || `command HTTP ${r.status}`);
  }
  return r.json();
}

export async function flaskStatus(): Promise<FlaskStatus> {
  const r = await fetch('api/boptest/status', { cache: 'no-store' });
  if (!r.ok) throw new Error(`status HTTP ${r.status}`);
  return r.json();
}

export async function flaskLivePoll(): Promise<{ signals: TwinSignals; info: SessionInfo | null; status: string; error: string | null }> {
  const [liveR, st] = await Promise.all([
    fetch('api/live', { cache: 'no-store' }),
    flaskStatus().catch(() => null),
  ]);
  const live = liveR.ok ? await liveR.json() : null;
  const status = live?.status || st?.status || 'unavailable';
  const sig = fromLiveMsg(live?.msg ?? null, status);
  if (st?.heat_sp_c !== undefined && st.heat_sp_c !== null) sig.setpointC = Number(st.heat_sp_c);
  if (st?.latest) {
    sig.zoneC = Number(st.latest.zone_C);
    sig.outdoorC = Number(st.latest.outdoor_C);
    sig.hpKw = Number(st.latest.hp_power_W) / 1000;
    sig.stepLabel = st.latest.clock;
    if (st.cdl_heating !== undefined && st.cdl_heating !== null) sig.heatOn = Boolean(st.cdl_heating);
  }
  if (status === 'paused') {
    sig.status = 'paused';
    sig.statusDot = 'warn';
  } else if (status === 'failed') {
    sig.status = 'unavailable';
    sig.statusDot = 'bad';
  } else if (status === 'running') {
    sig.status = 'running';
    sig.statusDot = 'ok';
  } else if (status === 'idle') {
    sig.status = 'idle';
    sig.statusDot = 'off';
  }
  const stepS = st?.step_s ?? 900;
  const simS = st?.latest?.time_s ?? null;
  const steps = st?.steps ?? 0;
  const info = simS === null ? null : { startS: simS - steps * stepS, simS, stepS, steps, fan: null };
  return { signals: sig, info, status: st?.status ?? 'unavailable', error: st?.error ?? null };
}

export async function flaskStart(mode: string, heatSp: number, stepS: number): Promise<void> {
  await flaskCommand({ action: 'start', mode, heat_sp_c: heatSp, step_s: stepS, period: 'peak_heat_day' });
}

export function flaskSignalsFromError(): TwinSignals {
  return emptySignals('unavailable');
}