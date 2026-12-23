/** Lesson 5 / BOPTEST /live message shape (subset we use). */
export type LiveMsg = {
  time?: string;
  outdoor?: number;
  names?: string[];
  temps?: number[];
  surfNames?: string[];
  surfTemps?: number[];
  month?: number;
  day?: number;
  hour?: number;
  minute?: number;
  stepsPerHour?: number;
  heatW?: number[];
  coolW?: number[];
  cdlHeating?: string;
  cdlCooling?: string;
  source?: string;
};

export type TwinSignals = {
  zoneC: number | null;
  outdoorC: number | null;
  setpointC: number | null;
  hpKw: number | null;
  heatOn: boolean | null;
  /** CDL decision at the present setpoints (Normal Framework only). Relays follow this one, see relay.ts. */
  callHeat: boolean | null;
  callCool: boolean | null;
  cdlMode: boolean;
  seq: number | null;
  simHours: number | null;
  stepLabel: string;
  status: 'idle' | 'running' | 'paused' | 'stopped' | 'stale' | 'unavailable';
  statusDot: 'ok' | 'warn' | 'bad' | 'off';
  epOverlayHour: number | null;
  surfByName: Map<string, number>;
};

export function emptySignals(status: TwinSignals['status'] = 'unavailable'): TwinSignals {
  return {
    zoneC: null,
    outdoorC: null,
    setpointC: null,
    hpKw: null,
    heatOn: null,
    callHeat: null,
    callCool: null,
    cdlMode: false,
    seq: null,
    simHours: null,
    stepLabel: '—',
    status,
    statusDot: 'off',
    epOverlayHour: null,
    surfByName: new Map(),
  };
}

export function fromLiveMsg(msg: LiveMsg | null, status: string): TwinSignals {
  if (!msg) return emptySignals(status === 'running' ? 'running' : 'unavailable');
  const zoneC = msg.temps?.[0] ?? null;
  const surfByName = new Map<string, number>();
  (msg.surfNames || []).forEach((n, i) => {
    const t = msg.surfTemps?.[i];
    if (t !== undefined && Number.isFinite(t)) surfByName.set(n.replace(/\s+/g, '').toUpperCase(), t);
  });
  const heatW = msg.heatW?.[0];
  const hourPart =
    msg.month && msg.day !== undefined
      ? `${String(msg.month).padStart(2, '0')}-${String(msg.day).padStart(2, '0')} ${String(msg.hour ?? 0).padStart(2, '0')}:${String(msg.minute ?? 0).padStart(2, '0')}`
      : msg.time || '—';
  return {
    zoneC,
    outdoorC: msg.outdoor ?? null,
    setpointC: null,
    hpKw: heatW !== undefined && Number.isFinite(heatW) ? heatW / 1000 : null,
    heatOn: msg.cdlHeating === 'ON' ? true : msg.cdlHeating === 'OFF' ? false : null,
    callHeat: null,
    callCool: null,
    cdlMode: false,
    seq: null,
    simHours: null,
    stepLabel: hourPart,
    status: status as TwinSignals['status'],
    statusDot: status === 'running' ? 'ok' : status === 'idle' ? 'off' : 'warn',
    epOverlayHour: msg.hour ?? null,
    surfByName,
  };
}