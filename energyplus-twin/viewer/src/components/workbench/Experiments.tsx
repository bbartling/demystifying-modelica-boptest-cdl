import { useCallback, useEffect, useState } from 'react';
import { bars, type CaseRow, type Change, type Experiment, type PhysicsDoc, percent, short, show, worst } from '../../lib/physics';
import type { TwinServer } from '../../lib/twinServer';
import { Problem, useJob } from './parts';

const PERIODS = { week: { label: 'One summer week', start: [7, 1], days: 7 }, winter: { label: 'One winter week', start: [1, 15], days: 7 }, year: { label: 'The whole year', start: [1, 1], days: 365 } };
const step = (n: number): Change => ({ id: 'timestep', value: n });
const SETS: Record<string, { label: string; cases: { name: string; changes: Change[] }[] }> = {
  timestep: { label: 'Timestep: 1, 2, 3, 5, 10 and 15 minutes', cases: [1, 2, 3, 5, 10, 15].map((m) => ({ name: `${m} min`, changes: [step(60 / m)] })) },
  inside: { label: 'Convection inside', cases: ['TARP', 'Simple', 'AdaptiveConvectionAlgorithm'].map((v) => ({ name: v, changes: [step(60), { id: 'inside_convection', value: v }] })) },
  outside: { label: 'Convection outside', cases: ['DOE-2', 'TARP', 'MoWiTT', 'AdaptiveConvectionAlgorithm'].map((v) => ({ name: v, changes: [step(60), { id: 'outside_convection', value: v }] })) },
  air: { label: 'Zone air solution', cases: ['ThirdOrderBackwardDifference', 'AnalyticalSolution', 'EulerMethod'].map((v) => ({ name: v, changes: [step(60), { id: 'zone_air', value: v }] })) },
  conduction: { label: 'Conduction: transfer functions and finite differences', cases: ['ConductionTransferFunction', 'ConductionFiniteDifference'].map((v) => ({ name: v, changes: [step(60), { id: 'conduction', value: v }] })) },
};
const LIVE = ['queued', 'running'];

export function Experiments({ server, doc, body, pending }: { server: TwinServer; doc: PhysicsDoc; body: { changes: Change[]; profile: string | null }; pending: number }) {
  const [what, setWhat] = useState('timestep');
  const [period, setPeriod] = useState<keyof typeof PERIODS>('week');
  const [list, setList] = useState<Experiment[]>([]);
  const [open, setOpen] = useState<Experiment | null>(null);
  const { busy, failure, run } = useJob();
  const chosen = what === 'mine' && !pending ? 'timestep' : what;

  const look = useCallback(async (id?: string) => {
    const all = (await server.request<{ experiments: Experiment[] }>('/api/experiments')).experiments.filter((e) => e.kind === 'sensitivity').reverse();
    setList(all);
    const key = id ?? all[0]?.id;
    if (key) setOpen(await server.request<Experiment>(`/api/experiments/${key}`));
  }, [server]);
  useEffect(() => void look().catch(() => undefined), [look]);
  const active = open && LIVE.includes(open.state) ? open.id : null;
  useEffect(() => {
    if (!active) return;
    const id = setInterval(() => void look(active).catch(() => undefined), 1000);
    return () => clearInterval(id);
  }, [active, look]);

  const start = () => run('start', async () => {
    const { start: from, days } = PERIODS[period];
    const cases = chosen === 'mine' ? [{ name: 'active model', changes: [] }, { name: 'my changes', ...body }] : SETS[chosen].cases;
    const title = `${chosen === 'mine' ? 'My changes' : SETS[chosen].label}, ${PERIODS[period].label.toLowerCase()}`;
    await look((await server.request<Experiment>('/api/experiments', { body: { title, cases, start: from, days } })).id);
  });

  return (
    <div data-testid="experiments">
      <p className="wb-muted">Variants run beside the active model, in their own processes. The first case is the reference. It is a simulation, not a measurement, so agreement does not prove accuracy.</p>
      <div className="wb-values">
        <label>Compare<select data-testid="experiment-set" value={chosen} onChange={(e) => setWhat(e.target.value)}>
          {pending > 0 && <option value="mine">My changes ({pending}) with the active model</option>}
          {Object.entries(SETS).map(([k, s]) => <option key={k} value={k}>{s.label}</option>)}
        </select></label>
        <label>Over<select data-testid="experiment-period" value={period} onChange={(e) => setPeriod(e.target.value as keyof typeof PERIODS)}>{Object.entries(PERIODS).map(([k, p]) => <option key={k} value={k}>{p.label}</option>)}</select></label>
        <button type="button" data-testid="experiment-start" disabled={!!busy || !!active} onClick={() => void start()}>{busy ? 'Starting…' : 'Run the experiment'}</button>
        {active && <button type="button" onClick={() => void run('stop', async () => { await server.request(`/api/experiments/${active}`, { method: 'DELETE' }); await look(active); })}>Cancel</button>}
      </div>
      <Problem failure={failure} />
      {list.length > 1 && <label className="wb-pick">Result<select value={open?.id ?? ''} onChange={(e) => void look(e.target.value)}>{list.map((e) => <option key={e.id} value={e.id}>{e.title || e.id.slice(0, 8)} ({e.state})</option>)}</select></label>}
      {open && LIVE.includes(open.state) && <p role="status">{open.state === 'queued' ? 'Waiting for another experiment…' : `Simulating: ${open.done} of ${open.total} cases are done.`}</p>}
      {open?.error && <p className="wb-bad" role="alert">{open.error}</p>}
      {open?.result && <Result title={open.title} result={open.result} other={open.model_sha256 !== doc.model_sha256 ? open.model_sha256 : null} />}
    </div>
  );
}

function Result({ title, result, other }: { title: string; result: NonNullable<Experiment['result']>; other: string | null }) {
  const rows = bars(result.cases);
  const most = Math.max(...rows.map((r) => r.difference), 1e-9);
  const slow = Math.max(...rows.map((r) => r.seconds), 1e-9);
  return (
    <figure className="wb-result" data-testid="experiment-result">
      <figcaption><b>{title}</b><span>Differences are from “{result.reference}”.</span></figcaption>
      {other && <p className="wb-warn">This result belongs to model {short(other)}, not to the active one.</p>}
      <div className="wb-bars" role="table" aria-label="Difference and computing time of each case">
        <div role="row" className="head"><span role="columnheader">Case</span><span role="columnheader">Zone temperature, RMS difference (K)</span><span role="columnheader">Computing time (s)</span></div>
        {rows.map((r) => (
          <div role="row" key={r.name} title={`${r.name}: ${r.difference} K, ${r.seconds} s`}>
            <span role="rowheader">{r.name}</span>
            <span role="cell"><i style={{ width: `${(72 * r.difference) / most}%` }} />{r.name === result.reference ? 'reference' : Number(r.difference.toPrecision(2))}</span>
            <span role="cell"><i style={{ width: `${(72 * r.seconds) / slow}%` }} />{r.seconds.toFixed(1)}</span>
          </div>
        ))}
      </div>
      {result.autosized && <p className="wb-warn">{result.autosized}</p>}
      <details><summary>All numbers</summary><Numbers cases={result.cases} /></details>
      <p className="wb-muted">{result.note}</p>
    </figure>
  );
}

function Numbers({ cases }: { cases: CaseRow[] }) {
  const pct = percent;
  const k = (v: number | null) => (v === null ? '–' : v.toFixed(3));
  return (
    <div className="wb-scroll"><table>
      <thead><tr><th>Case</th><th>Electricity</th><th>Heating load</th><th>Cooling load</th><th>Peak power</th><th>Zone MAE K</th><th>Zone max K</th><th>Supply RMS K</th><th>Humidity RMS %</th><th>HVAC starts</th><th>Warnings</th><th>Severe</th><th>ms per min</th><th>Memory MB</th></tr></thead>
      <tbody>{cases.map((c) => c.state !== 'done' || !c.difference ? <tr key={c.name}><th>{c.name}</th><td colSpan={13} className="wb-bad">{c.error ?? c.blocked[0]}</td></tr> : (
        <tr key={c.name}><th>{c.name}</th><td>{pct(c.difference.energy.electricity?.difference_pct)}</td><td>{pct(c.difference.energy.heating_load?.difference_pct)}</td><td>{pct(c.difference.energy.cooling_load?.difference_pct)}</td><td>{pct(c.difference.peak.electricity?.difference_pct)}</td>
          <td>{k(worst(c.difference.zone_temperature_k, 'mae'))}</td><td>{k(worst(c.difference.zone_temperature_k, 'max'))}</td><td>{k(worst(c.difference.supply_temperature_k, 'rmse'))}</td><td>{k(worst(c.difference.humidity_pct, 'rmse'))}</td>
          <td>{show(c.hvac_starts)}</td><td>{show(c.log?.warning)}</td><td>{show(c.log?.severe)}</td><td>{show(c.ms_per_simulated_minute)}</td><td>{show(c.memory_mb)}</td></tr>))}</tbody>
    </table></div>
  );
}
