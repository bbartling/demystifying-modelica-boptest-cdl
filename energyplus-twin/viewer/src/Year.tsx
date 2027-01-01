import { useEffect, useRef, useState } from 'react';
import { drop, json } from './api';

interface Run { controller: { id: string }; reference: { score: { nmbe_pct: number; cvrmse_pct: number } } | null; steps_per_hour: number; monthly_kwh: Record<string, number[]>; annual_kwh: Record<string, number>; peak_w: Record<string, number>; runtime_s: number }
interface Job { id: string; kind: string; state: 'queued' | 'running' | 'done' | 'failed' | 'cancelled'; done: number; total: number; error: string | null; created_at: string; model_sha256: string; result?: { runs: Run[] } | null }
const STEPS: [number, string][] = [[1, 'Hourly, fastest'], [4, '15 minutes, for calibration'], [6, '10 minutes'], [60, '1 minute, slowest']];
const CDL = 'cdl_thermostat'; // an FMU of the same CDL file that the edge runs as JavaScript, so it decides every minute
export const MONTHS = 'Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec'.split(' ');
export const kwh = (v: number) => Math.round(v).toLocaleString('en-US');
const took = (s: number) => (s < 90 ? `${Math.round(s)} s` : s < 5400 ? `${Math.round(s / 60)} min` : `${(s / 3600).toFixed(1)} h`);
const busy = (j: Job | null) => j?.state === 'queued' || j?.state === 'running';

/** One whole year of the active model, started here or by the AI agent over POST /api/annual. It runs on the server, so the page may be closed. */
export default function Year({ sha256 }: { sha256: string }) {
  const [steps, setSteps] = useState(1), [cdl, setCdl] = useState(false), [job, setJob] = useState<Job | null>(null), [error, setError] = useState(''), since = useRef<{ at: number; day: number } | null>(null), on = busy(job);
  useEffect(() => {
    let alive = true;
    const look = async () => {
      const { experiments } = await json<{ experiments: Job[] }>('/api/experiments'), mine = experiments.filter((e) => e.kind === 'annual' && e.model_sha256 === sha256);
      const newest = mine.filter((e) => e.state === 'done' || busy(e)).sort((a, b) => b.created_at.localeCompare(a.created_at))[0];
      if (alive && newest) setJob(busy(newest) ? newest : await json<Job>(`/api/experiments/${newest.id}`));
    };
    look().catch(() => {}); // a server without this job list has nothing to show here
    return () => { alive = false; };
  }, [sha256]);
  useEffect(() => {
    if (!on || !job) return;
    const t = setInterval(() => json<Job>(`/api/experiments/${job.id}`).then((j) => { if (!since.current && j.done) since.current = { at: Date.now(), day: j.done }; setJob(j); }, () => {}), 1000);
    return () => clearInterval(t);
  }, [on, job?.id]);
  const start = async () => { setError(''); since.current = null; try { setJob(await json<Job>('/api/annual', cdl ? { controllers: [CDL] } : { controllers: ['native'], steps_per_hour: steps })); } catch (e) { setError((e as Error).message); } };
  const stop = () => job && drop(`/api/experiments/${job.id}`).then(() => setJob({ ...job, state: 'cancelled' }), (e) => setError(e.message));
  const run = job?.state === 'done' ? job.result?.runs[0] : undefined, s = since.current, left = s && job && job.done > s.day + 3 ? ((Date.now() - s.at) / 1000 / (job.done - s.day)) * (job.total - job.done) : null;
  return (
    <section className="yearrun">
      <header>
        <div><h3>Simulate a year</h3><p className="soft">{on ? (job!.done ? `Day ${job!.done} of ${job!.total}${left ? `, about ${took(left)} left` : ''}` : job!.state === 'queued' ? 'Waiting for another simulation' : 'EnergyPlus is starting') : 'The whole building, with its own weather file. A large building can take hours.'}</p></div>
        {!on && <label>Control<select value={String(cdl)} onChange={(e) => setCdl(e.target.value === 'true')}><option value="false">As in the model</option><option value="true">CDL thermostat of the edge</option></select></label>}
        {!on && cdl && <label>Time step<select disabled><option>1 minute</option></select></label>}
        {!on && !cdl && <label>Time step<select value={steps} onChange={(e) => setSteps(Number(e.target.value))}>{STEPS.map(([n, name]) => <option key={n} value={n}>{name}</option>)}</select></label>}
        <button onClick={on ? stop : start} data-stop={on || undefined}>{on ? 'Stop' : 'Simulate'}</button>
      </header>
      {on && <progress value={job!.done} max={job!.total} aria-label="Days simulated" />}
      {(error || job?.state === 'failed') && <p role="alert">{error || job!.error}</p>}
      {run && <Result run={run} at={job!.created_at} />}
    </section>
  );
}

const FUELS: [string, string][] = [['electricity', 'Electricity'], ['gas', 'Gas']];
function Result({ run, at }: { run: Run; at: string }) {
  const fuels = FUELS.filter(([k]) => run.annual_kwh[k] > 0.5), step = STEPS.find(([n]) => n === run.steps_per_hour)?.[1].split(',')[0] ?? `${60 / run.steps_per_hour} minutes`;
  return (
    <>
      <dl className="totals">
        {fuels.map(([k, name]) => <div key={k}><dt>{name}</dt><dd>{kwh(run.annual_kwh[k])} kWh</dd></div>)}
        {run.peak_w.electricity > 0 && <div><dt>Highest electric load</dt><dd>{(run.peak_w.electricity / 1000).toFixed(1)} kW</dd></div>}
        {run.reference?.score && <div><dt>Against the bills</dt><dd>{Math.abs(run.reference.score.nmbe_pct).toFixed(1)}% a year, {run.reference.score.cvrmse_pct.toFixed(1)}% by month</dd></div>}
        {run.controller.id === CDL && <div><dt>Control</dt><dd>CDL</dd></div>}
        <div><dt>Time step</dt><dd>{step}</dd></div><div><dt>Took</dt><dd>{took(run.runtime_s)}</dd></div>
      </dl>
      <details className="fold"><summary>Year by month<span>{new Date(at).toLocaleString('en-US', { dateStyle: 'medium', timeStyle: 'short' })}</span></summary>
        <table><thead><tr><th>Month</th>{fuels.map(([k, name]) => <th key={k}>{name}, kWh</th>)}</tr></thead><tbody>{MONTHS.map((m, i) => <tr key={m}><td>{m}</td>{fuels.map(([k]) => <td key={k}>{kwh(run.monthly_kwh[k][i])}</td>)}</tr>)}</tbody></table></details>
    </>
  );
}
