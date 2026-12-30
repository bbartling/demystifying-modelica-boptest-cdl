import { useCallback, useEffect, useState } from 'react';
import { type Contract, gateText } from '../lib/contract';
import type { TwinServer } from '../lib/twinServer';
import { signed } from '../lib/twinView';
import { Problem, useJob } from './workbench/parts';

type Which = 'native' | 'cdl_thermostat';
type Year = {
  controller: { id: Which; label: string; runs_in: string }; steps_per_hour: number; annual_kwh: Record<string, number>; hvac_starts: number | null; decisions: number | null; runtime_s: number;
  log: { warning?: number; severe?: number }; reference: null | { bills: string; score: { nmbe_pct: number; cvrmse_pct: number; n: number; p: number }; largest_month_difference_kwh: number; repeats_stored_score: boolean | null };
};
type Result = {
  runs: Year[]; note: string; model: { version_id: string; revision: number | null }; engine: { version: string; build: string | null }; weather: { sha256: string; station: string | null };
  schedules: { count: number; setpoints: { zone: string; heating_schedule: string; cooling_schedule: string }[] | null }; physics: { conduction: string; inside_convection: string; outside_convection: string; zone_air: string; profiles: string[] };
  difference: null | { zone_temperature_k: Record<string, { rmse: number; max: number }> };
};
type Job = { id: string; kind: string; state: string; done: number; total: number; created_at: string; error: string | null; result: Result | null };
type Fit = { fit_id: string; state: string; created_at: string; origin: string; improves_holdout: Record<string, boolean | null> | null };

const LIVE = ['queued', 'running'];
const kwh = (v: number | undefined) => (v === undefined ? '–' : Math.round(v).toLocaleString('en-US'));
const CHOICES: Record<string, { label: string; controllers: Which[] }> = {
  native: { label: "The model's own schedules and thermostats", controllers: ['native'] },
  both: { label: "The model's own, and the CDL thermostat beside it", controllers: ['native', 'cdl_thermostat'] },
};

/** Simulates a year now. The stored score above it is a file and is never changed by this. */
export function FreshYear({ server, contract, where }: { server: TwinServer; contract: Contract; where: string }) {
  const closed = gateText(contract, 'annual', where);
  const [choice, setChoice] = useState('native');
  const [job, setJob] = useState<Job | null>(null);
  const { busy, failure, run } = useJob();
  const read = useCallback(async (id: string) => setJob(await server.request<Job>(`/api/experiments/${id}`)), [server]);
  useEffect(() => {
    if (closed) return;
    void server.request<{ experiments: Job[] }>('/api/experiments').then((d) => { const last = d.experiments.filter((e) => e.kind === 'annual').pop(); if (last) void read(last.id); }).catch(() => undefined);
  }, [server, closed, read]);
  const active = job && LIVE.includes(job.state) ? job.id : null;
  useEffect(() => {
    if (!active) return;
    const id = setInterval(() => void read(active).catch(() => undefined), 1000);
    return () => clearInterval(id);
  }, [active, read]);
  if (closed) return <p data-testid="fresh-closed">{closed}</p>;
  const start = () => run('start', async () => setJob(await server.request<Job>('/api/annual', { body: { controllers: CHOICES[choice].controllers } })));
  return (
    <div data-testid="fresh-year">
      <div className="fresh-row">
        <label>Controlled by <select value={choice} data-testid="fresh-choice" onChange={(e) => setChoice(e.target.value)}>{Object.entries(CHOICES).map(([k, c]) => <option key={k} value={k}>{c.label}</option>)}</select></label>
        <button type="button" data-testid="fresh-start" disabled={!!busy || !!active} onClick={() => void start()}>{busy ? 'Starting…' : 'Simulate a year now'}</button>
        {active && <button type="button" onClick={() => void run('stop', async () => { await server.request(`/api/experiments/${active}`, { method: 'DELETE' }); await read(active); })}>Cancel</button>}
      </div>
      <Problem failure={failure} />
      {active && job && <p role="status">{job.state === 'queued' ? 'Waiting for another simulation…' : `EnergyPlus simulates 365 days. ${job.done} of ${job.total} years are done.`}</p>}
      {job?.error && <p className="bad" role="alert">{job.error}</p>}
      {job?.state === 'cancelled' && <p role="status">Cancelled. Nothing was kept.</p>}
      {job?.result && <Answer result={job.result} at={job.created_at} />}
    </div>
  );
}

function Answer({ result, at }: { result: Result; at: string }) {
  const p = result.physics, gaps = Object.entries(result.difference?.zone_temperature_k ?? {});
  return (
    <div data-testid="fresh-result">
      <div className="fresh-scroll"><table>
        <thead><tr><th>Controller</th><th>Steps per hour</th><th>Electricity kWh</th><th>Gas kWh</th><th>Heating</th><th>Cooling</th><th>Fans</th><th>Starts</th><th>Against the stored bills</th></tr></thead>
        <tbody>{result.runs.map((r) => (
          <tr key={r.controller.id}><th>{r.controller.label}<br /><small>{r.controller.runs_in}</small></th><td>{r.steps_per_hour}</td><td>{kwh(r.annual_kwh.electricity)}</td><td>{kwh(r.annual_kwh.gas)}</td><td>{kwh(r.annual_kwh.heating)}</td><td>{kwh(r.annual_kwh.cooling)}</td><td>{kwh(r.annual_kwh.fans)}</td><td>{kwh(r.hvac_starts ?? undefined)}</td>
            <td>{r.reference ? <>{signed(r.reference.score.nmbe_pct, 2)} % / {r.reference.score.cvrmse_pct.toFixed(2)} %</> : 'no bills for this model'}</td></tr>))}</tbody>
      </table></div>
      {result.runs.map((r) => r.reference?.repeats_stored_score !== undefined && r.reference?.repeats_stored_score !== null && (
        <p key={r.controller.id} className={r.reference.repeats_stored_score ? 'good' : 'bad'} data-testid="fresh-repeats">{r.reference.repeats_stored_score ? 'This year repeats the stored score: every month is the same.' : `This year does not repeat the stored score. The largest difference in a month is ${r.reference.largest_month_difference_kwh} kWh.`}</p>))}
      {gaps.length > 0 && <p>Zone temperature between the two controllers: {gaps.map(([z, g]) => `${z} ${g.rmse.toFixed(2)} K RMS, at most ${g.max.toFixed(2)} K`).join('; ')} (hourly means).</p>}
      <dl className="fresh-facts">
        <dt>Simulated</dt><dd>{new Date(at).toLocaleString()}</dd>
        <dt>Model</dt><dd><code>{result.model.version_id}</code>{result.model.revision !== null && `, revision ${result.model.revision}`}</dd>
        <dt>Weather</dt><dd>{result.weather.station ?? 'station not named'} <code>{result.weather.sha256.slice(0, 12)}</code>, a typical year unless you imported a measured one</dd>
        <dt>Setpoint schedules</dt><dd>{result.schedules.setpoints ? result.schedules.setpoints.map((s) => `${s.zone}: ${s.heating_schedule} / ${s.cooling_schedule}`).join('; ') : 'not a plain dual setpoint'} ({result.schedules.count} schedules in the model)</dd>
        <dt>Physics</dt><dd>{p.profiles.length ? `profile ${p.profiles.join(', ')}` : 'no named profile'}: {p.conduction}, {p.inside_convection} inside, {p.outside_convection} outside, {p.zone_air}</dd>
        <dt>Engine</dt><dd>EnergyPlus {result.engine.version}. {result.runs.map((r) => `${r.log.warning ?? 0} warnings and ${r.log.severe ?? 0} severe errors in ${r.runtime_s.toFixed(0)} s`).join('; ')}</dd>
      </dl>
      <p>{result.note}</p>
    </div>
  );
}

/** Fitting and its check on bills that were held back. It is done on the Operator page; here is only what exists. */
export function FitsAndHoldouts({ server, contract, where, onOperator }: { server: TwinServer; contract: Contract; where: string; onOperator?: () => void }) {
  const closed = gateText(contract, 'fits', where);
  const [fits, setFits] = useState<Fit[] | null>(null), [error, setError] = useState('');
  useEffect(() => { if (!closed) void server.request<{ fits: Fit[] }>('/api/calibration/fits').then((d) => setFits(d.fits)).catch((e) => setError((e as Error).message)); }, [server, closed]);
  if (closed) return <p>{closed}</p>;
  const done = fits?.filter((f) => f.state === 'done') ?? [], last = done.reduce<Fit | null>((a, f) => (!a || f.created_at > a.created_at ? f : a), null);
  return (
    <div data-testid="fits">
      {error ? <p className="bad">{error}</p> : !fits ? <p>Reading…</p> : !last ? <p>No fit was made on this server. A fit needs bills with dates, and some of them are held back before it starts.</p> : (
        <p>{done.length} finished {done.length === 1 ? 'fit' : 'fits'}. The newest is from {new Date(last.created_at).toLocaleString()}, on {last.origin} bills. On the bills held back it is {Object.entries(last.improves_holdout ?? {}).map(([f, v]) => `${v === null ? 'not judged' : v ? 'better' : 'not better'} for ${f.replace('_', ' ')}`).join(', ')} than before.</p>)}
      {onOperator && <button type="button" onClick={onOperator}>Bills, fit and holdout on the Operator page</button>}
    </div>
  );
}
