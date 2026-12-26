import { SetpointStepper } from './SetpointStepper';
import { centerOf, type Setpoints } from '../lib/setpoints';
import type { Run, TracePoint } from '../lib/twinServer';
import { type Call, residual, signed } from '../lib/twinView';
import { formatTemp, type UnitMode } from '../lib/units';
import type { RealZone } from '../lib/useRealPoints';

type Props = {
  simC: number | null;
  real: RealZone | null;
  /** Only the live clock has the simulator and the sensor at the same time of day. */
  comparable: boolean;
  trace: TracePoint[];
  runStart: Run | null;
  unit: UnitMode;
  sp: Setpoints;
  separate: boolean;
  active: boolean;
  applied: boolean;
  call: Call | null;
  controller: string;
  runsOn?: string;
  onZone: (c: number) => void;
  onSide: (which: 'heat' | 'cool', c: number) => void;
  onSeparate: (on: boolean) => void;
};

const CALL = { heat: 'Heating', cool: 'Cooling', none: 'Satisfied' };

export function ThermostatPanel(p: Props) {
  const delta = p.comparable ? residual(p.real?.c ?? null, p.simC, p.unit) : null;
  return (
    <section className="card" data-testid="thermostat">
      <h2>
        <span className="title-row">Thermostat <b className={`call ${p.call ?? ''}`} data-testid="call">{p.call ? CALL[p.call] : 'Off'}</b></span>
        <small className="ctrl-meta">{p.controller}{p.runsOn ? ` · ${p.runsOn}` : ''}</small>
      </h2>
      <div className="temps">
        <div className="sim"><small>EnergyPlus</small><strong data-testid="sim-zone">{formatTemp(p.simC, p.unit)}</strong></div>
        {p.real && <div className="real" title={p.real.name}><small>Real BACnet</small><strong data-testid="real-zone">{formatTemp(p.real.c, p.unit)}</strong></div>}
      </div>
      {p.real && (
        <div className="delta" data-testid="residual" title="Real minus simulated zone temperature, live clock only">
          Δ = <span className="real">Real</span> − <span className="sim">Sim</span> = <strong>{signed(delta)}{delta === null ? '' : ` °${p.unit}`}</strong>
        </div>
      )}
      {p.real?.error && <div className="real note">{p.real.name} {p.real.error}</div>}
      {p.separate ? (
        <>
          <SetpointStepper large id="heat-sp" label="Heat to" color="#ff8a4c" unit={p.unit} valueC={p.sp.heat} onChange={(c) => p.onSide('heat', c)} />
          <SetpointStepper large id="cool-sp" label="Cool to" color="#5bd0ff" unit={p.unit} valueC={p.sp.cool} onChange={(c) => p.onSide('cool', c)} />
        </>
      ) : (
        <SetpointStepper large id="zone-sp" label="Set to" color="#3dba9d" unit={p.unit} valueC={centerOf(p.sp)} onChange={p.onZone} />
      )}
      <div className="row">
        <label><input type="checkbox" data-testid="separate" checked={p.separate} onChange={(e) => p.onSeparate(e.target.checked)} /> Heat / cool</label>
        <span data-testid="applied">{!p.active ? '' : p.applied ? 'In use' : 'Sending…'}</span>
      </div>
      <Trace {...p} />
    </section>
  );
}

const W = 236;
const H = 64;
const SPAN = 6 * 3600000;

/** Simulated zone in blue; in live time also the last hours of the real sensor in amber, on the same axes. */
function Trace({ trace, real, runStart, unit }: Props) {
  const now = Date.now();
  const at = runStart && trace.length ? (step: number) => now - (trace[trace.length - 1].step - step) * 60000 : null;
  const sim = trace.map((q) => ({ t: at ? at(q.step) : q.step, c: q.c }));
  const field = at ? (real?.history ?? []) : [];
  const all = [...sim, ...field];
  if (sim.length < 2) return null;
  const from = at ? Math.max(now - SPAN, Math.min(...all.map((q) => q.t))) : sim[0].t;
  const to = at ? now : sim[sim.length - 1].t;
  const low = Math.min(...all.map((q) => q.c)) - 0.3;
  const high = Math.max(...all.map((q) => q.c)) + 0.3;
  const line = (rows: { t: number; c: number }[]) =>
    rows.filter((q) => q.t >= from).map((q, i) => `${i ? 'L' : 'M'}${(((q.t - from) / Math.max(1, to - from)) * W).toFixed(1)},${(H - ((q.c - low) / (high - low)) * H).toFixed(1)}`).join('');
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="trace" role="img" aria-label="Zone temperature over time">
      {field.length > 1 && <path d={line(field)} stroke="var(--real)" strokeDasharray="5 3" />}
      <path d={line(sim)} stroke="var(--sim)" />
      <text x="2" y="9">{formatTemp(high, unit)}</text>
      <text x="2" y={H - 2}>{formatTemp(low, unit)}</text>
    </svg>
  );
}
