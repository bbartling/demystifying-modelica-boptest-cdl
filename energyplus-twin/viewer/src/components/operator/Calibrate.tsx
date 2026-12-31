import { useEffect, useState } from 'react';
import { readBills, seenWords } from '../../lib/operator';
import { short } from '../../lib/physics';
import type { TwinServer } from '../../lib/twinServer';
import { Problem, useJob } from '../workbench/parts';
import { useKept } from './useKept';

type State = 'queued' | 'running' | 'done' | 'failed' | 'cancelled' | 'interrupted';
type Job = { state: State; error: string | null; progress: { simulations_done: number; expected: number | null; stopping: boolean } | null };
type Observation = { id: string; fuel: string; start: string; end: string; days: number; kwh: number; usable: boolean; reasons: string[] };
type Note = { code?: string; severity?: string; message?: string; records?: number[] };
type Bills = { bills_id: string; title: string; origin: string; tz: string; evidence: string; usable: number; observations: Observation[]; findings: Note[]; weather: { kind: string; years: number[]; city?: string }[] };
type Parameter = { id: string; label: string; value: number | null; unit: string | null; low: number | null; high: number | null; assumed: string[]; status?: 'eligible' | 'locked'; reason?: string; locked?: string | null; remaining_uncertainty?: number | null };
type Plan = Job & { plan_id: string; bills_id: string; origin: string; model: { version_id: string; sha256: string }; split: { id: string; fuel: string; start: string; end: string; days: number; kwh: number; use: 'fit' | 'holdout' | 'excluded'; reason: string }[]; parameters: Parameter[]; warnings: string[]; fit_id: string | null; holdout_seen_before: { how: string }[];
  answer: null | { parameters: Parameter[]; fit: string[]; order: string[]; correlation: number[][] | null; prior_sensitivity: { note: string }; timestep_check?: { used_per_hour: number; model_per_hour: number; largest_difference_in_bill_uncertainties: number; total_percent: Record<string, number> } } };
type Score = { n: number; p: number; nmbe_pct: number | null; cvrmse_pct: number | null; note?: string };
type Fit = Job & { fit_id: string; plan_id: string; candidate_id: string | null; candidate_open?: boolean | null; answer: null | { holdout_seen_before?: { how: string; same_values?: boolean }[]; parameters: { id: string; unit: string | null; before: number; after: number; low: number; high: number; interval_95_with_locked: [number, number] | null; at_bound: string | null }[]; scores: Record<string, { fit: { before: Score; after: Score }; holdout: { before: Score; after: Score }; improves_holdout: boolean | null }>; warnings: string[]; statement: string } };

const busyState = (j: Job | null) => j?.state === 'queued' || j?.state === 'running';
const fuelName = (f: string) => (f === 'natural_gas' ? 'Gas' : 'Electricity');
const n = (v: number | null | undefined, digits = 3) => (v == null ? '—' : String(Number(v.toPrecision(digits))));
const FORMAT = 'meter,fuel,from,to,value,unit,estimated\nE1,electricity,2025-01-06,2025-02-04,1897,kWh\nG1,gas,2025-01-08,2025-02-07,212,therm,estimated';

/** A job that is asked for every second while it works. The old answer stays while the connection is gone. */
function useWork<T extends Job>(server: TwinServer, path: string | null, round: string) {
  const [turn, setTurn] = useState(0);
  const kept = useKept<T>(server, path, `${round} ${turn}`);
  useEffect(() => { if (!busyState(kept.doc)) return; const t = setTimeout(() => setTurn((x) => x + 1), 1000); return () => clearTimeout(t); }, [kept.doc, kept.error, turn]);
  return { ...kept, again: () => setTurn((x) => x + 1) };
}

function Progress({ job, name, path, server, onChange }: { job: Job; name: string; path: string; server: TwinServer; onChange: () => void }) {
  const { busy, failure, run } = useJob();
  const p = job.progress;
  return (
    <div className="op-progress" role="status">
      {busyState(job) ? <><span>{p?.stopping ? 'Stopping' : job.state === 'queued' ? 'Waiting for its turn' : `Computing the ${name}`}{p ? `: ${p.simulations_done}${p.expected && p.simulations_done <= p.expected ? ` of about ${p.expected}` : ''} simulations` : ''}</span>
        <progress max={p?.expected ?? undefined} value={p?.expected && p.simulations_done <= p.expected ? p.simulations_done : undefined} aria-label={`Progress of the ${name}`} />
        <button type="button" disabled={!!busy || p?.stopping} onClick={() => void run('stop', async () => { await server.request(path, { method: 'DELETE' }); onChange(); })}>Stop</button></>
        : job.state !== 'done' && <><span className="wb-warn">The {name} is {job.state}. {job.error}</span><button type="button" disabled={!!busy} onClick={() => void run('resume', async () => { await server.request(`${path}/resume`, { method: 'POST' }); onChange(); })}>Go on</button></>}
      <Problem failure={failure} />
    </div>
  );
}

export function Calibrate({ server, round, onImport }: { server: TwinServer; round: string; onImport: () => void }) {
  const [added, setAdded] = useState(0);
  const again = `${round} ${added}`;
  const { doc: bills, error, status } = useKept<{ bills: { bills_id: string; title: string; origin: string; observations: number; usable: number }[] }>(server, '/api/calibration/bills', again);
  const { doc: plans } = useKept<{ plans: { plan_id: string; bills_id: string; state: State; created_at: string }[] }>(server, '/api/calibration/plans', again);
  const [pickedBills, setBills] = useState(''), [pickedPlan, setPlan] = useState('');
  if (status === 404) return <p className="wb-muted">This server is older and has no calibration with bills.</p>;
  if (error && !bills) return <p className="wb-warn">{error}</p>;
  if (!bills || !plans) return <p className="wb-muted" role="status">Reading bills and plans…</p>;
  const billsId = bills.bills.find((b) => b.bills_id === pickedBills)?.bills_id ?? bills.bills.at(-1)?.bills_id ?? '';
  const own = plans.plans.filter((p) => p.bills_id === billsId), planId = pickedPlan === 'new' ? '' : own.find((p) => p.plan_id === pickedPlan)?.plan_id ?? own.at(-1)?.plan_id ?? '';
  return (
    <div className="op-calibrate" data-testid="op-calibrate">
      <section className="wb-box"><h4>1. Bills</h4>
        {!!bills.bills.length && <label className="wb-pick">Stored bills<select value={billsId} onChange={(e) => { setBills(e.target.value); setPlan(''); }}>{bills.bills.map((b) => <option key={b.bills_id} value={b.bills_id}>{b.title || short(b.bills_id)}, {b.origin}, {b.usable} of {b.observations} usable</option>)}</select></label>}
        {billsId && <BillsShown server={server} id={billsId} round={round} />}
        <AddBills server={server} open={!bills.bills.length} onAdded={(id) => { setBills(id); setPlan(''); setAdded((x) => x + 1); }} />
      </section>
      {billsId && <section className="wb-box"><h4>2. Holdout and parameters</h4>
        {!!own.length && <label className="wb-pick">Plan<select value={planId || 'new'} onChange={(e) => setPlan(e.target.value)}>{own.map((p, i) => <option key={p.plan_id} value={p.plan_id}>Plan {i + 1}, {new Date(p.created_at).toLocaleString('en-GB', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })}</option>)}<option value="new">Make another plan</option></select></label>}
        {planId ? <PlanShown key={planId} server={server} id={planId} round={round} onImport={onImport} /> : <AddPlan key={billsId} server={server} billsId={billsId} onAdded={(id) => { setPlan(id); setAdded((x) => x + 1); }} />}
      </section>}
    </div>
  );
}

function BillsShown({ server, id, round }: { server: TwinServer; id: string; round: string }) {
  const { doc, error } = useKept<Bills>(server, `/api/calibration/bills/${id}`, round);
  if (!doc) return <p className="wb-muted">{error || 'Reading the bills…'}</p>;
  return (
    <>
      <p>{doc.origin === 'synthetic' ? <span className="fc-tag warn">Made bills, no real building</span> : <span className="fc-tag ok">Measured bills</span>} From: {doc.evidence}. Weather: {doc.weather.map((w) => `${w.kind}${w.city ? `, ${w.city}` : ''}, ${w.years.join(', ')}`).join('; ')}.</p>
      {doc.findings.map((f, i) => <p key={i} className={f.severity === 'info' ? 'wb-muted' : 'wb-warn'}>{f.records?.length ? `Line ${f.records.map((r) => r + 1).join(', ')} of the bills: ` : ''}{f.message}</p>)}
      <details><summary>{doc.observations.length} bills in kWh</summary><div className="fc-scroll op-tall" tabIndex={0} role="group" aria-label="Bills in kWh"><table><thead><tr><th>Fuel</th><th>From</th><th>To</th><th>Days</th><th>kWh</th><th className="fc-left">Use</th></tr></thead>
        <tbody>{doc.observations.map((o) => <tr key={o.id}><td>{fuelName(o.fuel)}</td><td>{o.start}</td><td>{o.end}</td><td>{o.days}</td><td>{o.kwh.toFixed(0)}</td><td className="fc-left">{o.usable ? 'usable' : `not used: ${o.reasons.join('; ')}`}</td></tr>)}</tbody></table></div></details>
    </>
  );
}

function AddBills({ server, open, onAdded }: { server: TwinServer; open: boolean; onAdded: (id: string) => void }) {
  const { doc: imports } = useKept<{ imports: { id: string; title: string; model_file: string; weather_file: string | null }[] }>(server, '/api/model/imports');
  const [f, setF] = useState({ title: '', tz: 'America/Chicago', origin: 'measured', evidence: '', text: '', weather: 'active', kind: 'actual', heat: '', heatUnit: 'Btu/ft3', join: 'no' });
  const set = (key: keyof typeof f) => (e: { target: { value: string } }) => setF({ ...f, [key]: e.target.value });
  const { busy, failure, run } = useJob();
  const withWeather = imports?.imports.filter((i) => i.weather_file) ?? [];
  return (
    <details open={open || undefined}><summary data-testid="op-add-bills">Add bills</summary>
      <form className="wb-form" onSubmit={(e) => { e.preventDefault(); void run('bills', async () => {
        const body = { title: f.title, tz: f.tz, origin: f.origin, evidence: f.evidence, records: readBills(f.text), weather: { ...(f.weather === 'active' ? { version: 'active' } : { import_id: f.weather }), kind: f.kind }, heating_value: f.heat.trim() ? { value: Number(f.heat), unit: f.heatUnit, basis: 'higher' } : null, join_estimated: f.join === 'yes' };
        onAdded((await server.request<Bills>('/api/calibration/bills', { body, timeoutMs: 60000 })).bills_id);
      }); }}>
        <label>Name<input value={f.title} maxLength={200} onChange={set('title')} data-testid="op-bills-title" /></label>
        <label>Where the numbers come from<input value={f.evidence} required maxLength={2000} onChange={set('evidence')} data-testid="op-bills-evidence" /></label>
        <label>They are<select value={f.origin} onChange={set('origin')} data-testid="op-bills-origin"><option value="measured">measured in a building</option><option value="synthetic">made, for a test</option></select></label>
        <label>Time zone of the building<input value={f.tz} required onChange={set('tz')} /></label>
        <label>Weather file<select value={f.weather} onChange={set('weather')}><option value="active">of the active model</option>{withWeather.map((i) => <option key={i.id} value={i.id}>{i.weather_file}, from {i.title || i.model_file}</option>)}</select></label>
        <label>That weather is<select value={f.kind} onChange={set('kind')} data-testid="op-bills-kind"><option value="actual">measured in the years of the bills</option><option value="typical">a typical year</option></select></label>
        <label>Heating value of the gas, for ccf and m³<input inputMode="decimal" value={f.heat} onChange={set('heat')} placeholder="not needed for kWh or therm" /></label>
        <label>Its unit (higher heating value)<select value={f.heatUnit} onChange={set('heatUnit')}><option>Btu/ft3</option><option>MJ/m3</option><option>kWh/m3</option></select></label>
        <label>A bill with an estimated reading<select value={f.join} onChange={set('join')}><option value="no">is left out, and the next one too</option><option value="yes">counts as one longer bill with the next one</option></select></label>
        <label className="op-wide">Bills, one line each. The last day is the day of the next reading. Periods may be irregular. Units: kWh, MWh, therm, ccf, MMBtu, GJ, m3
          <textarea rows={6} required value={f.text} onChange={set('text')} placeholder={FORMAT} spellCheck={false} data-testid="op-bills-text" /></label>
        <button type="submit" disabled={!!busy} data-testid="op-bills-save">{busy ? 'Reading…' : 'Keep these bills'}</button>
      </form>
      <small>Bills are kept as they are and can not be changed later. A bill that can not be used is named and left out.</small>
      <Problem failure={failure} />
    </details>
  );
}

const OPEN: [string, string][] = [['infiltration', 'Infiltration'], ['plug_load', 'Plug loads'], ['lighting', 'Lighting']];
function AddPlan({ server, billsId, onAdded }: { server: TwinServer; billsId: string; onAdded: (id: string) => void }) {
  const [holdout, setHoldout] = useState(''), [hours, setHours] = useState('no'), [steps, setSteps] = useState('own'), [fault, setFault] = useState({ start: '', end: '', reason: '' });
  const [open, setOpen] = useState<Record<string, { low: string; high: string; evidence: string }>>({});
  const { busy, failure, run } = useJob();
  const put = (id: string, key: 'low' | 'high' | 'evidence', v: string) => setOpen((o) => ({ ...o, [id]: { ...(o[id] ?? { low: '', high: '', evidence: '' }), [key]: v } }));
  const number = (v: string) => { const x = Number(v.replace(',', '.')); if (!Number.isFinite(x)) throw new Error(`“${v}” is no number.`); return x; };
  return (
    <form className="wb-form" data-testid="op-add-plan" onSubmit={(e) => { e.preventDefault(); void run('plan', async () => {
      const parameters = Object.entries(open).filter(([, p]) => p.low.trim() || p.high.trim() || p.evidence.trim()).map(([id, p]) => ({ id, ...(p.low.trim() ? { low: number(p.low) } : {}), ...(p.high.trim() ? { high: number(p.high) } : {}), ...(p.evidence.trim() ? { known: true, evidence: p.evidence } : {}) }));
      const body = { bills_id: billsId, holdout: { start: holdout }, schedules_known: hours === 'yes', parameters, ...(steps === 'own' ? {} : { steps_per_hour: Number(steps) }), exclude: fault.start && fault.end ? [fault] : [] };
      onAdded((await server.request<Plan>('/api/calibration/plans', { body, timeoutMs: 60000 })).plan_id);
    }); }}>
      <label>Hold back every bill from this day on<input type="date" required value={holdout} onChange={(e) => setHoldout(e.target.value)} data-testid="op-holdout" /></label>
      <label>The operating hours in the model<select value={hours} onChange={(e) => setHours(e.target.value)}><option value="no">are assumed</option><option value="yes">were read from the building</option></select></label>
      <label>Time step of the simulations<select value={steps} onChange={(e) => setSteps(e.target.value)} data-testid="op-steps"><option value="own">of the model</option><option value="4">15 minutes, often much quicker</option></select></label>
      <fieldset><legend>What may be fitted. Without bounds the server assumes some and says so. A measured value stays as it is.</legend>
        <div className="op-open">{OPEN.map(([id, name]) => <div key={id} role="group" aria-label={name}><b>{name}</b>
          <label>Lowest<input inputMode="decimal" onChange={(e) => put(id, 'low', e.target.value)} /></label><label>Highest<input inputMode="decimal" onChange={(e) => put(id, 'high', e.target.value)} /></label>
          <label>Measured already? How<input onChange={(e) => put(id, 'evidence', e.target.value)} /></label></div>)}</div></fieldset>
      <fieldset><legend>Leave out a time with a known fault, if there was one</legend>
        <div className="op-open"><div><label>From<input type="date" value={fault.start} onChange={(e) => setFault({ ...fault, start: e.target.value })} /></label><label>First day after it<input type="date" value={fault.end} onChange={(e) => setFault({ ...fault, end: e.target.value })} /></label><label>What was wrong<input value={fault.reason} required={!!fault.start} onChange={(e) => setFault({ ...fault, reason: e.target.value })} /></label></div></div></fieldset>
      <button type="submit" disabled={!!busy} data-testid="op-plan-save">{busy ? 'Asking…' : 'Ask what the bills can tell'}</button>
      <p className="wb-muted">The held back bills are not looked at before the fit has ended.</p>
      <Problem failure={failure} />
    </form>
  );
}

function PlanShown({ server, id, round, onImport }: { server: TwinServer; id: string; round: string; onImport: () => void }) {
  const path = `/api/calibration/plans/${id}`, { doc, error, again } = useWork<Plan>(server, path, round), { busy, failure, run } = useJob();
  if (!doc) return <p className="wb-muted">{error || 'Reading the plan…'}</p>;
  const a = doc.answer, count = (use: string) => doc.split.filter((s) => s.use === use).length;
  const alike = a?.correlation ? a.order.flatMap((x, i) => a.order.slice(i + 1).map((y, j) => ({ x, y, r: a.correlation![i][i + 1 + j] }))).filter((p) => Math.abs(p.r) > 0.8) : [];
  return (
    <>
      <p data-testid="op-split">Model <code>{doc.model.version_id}</code>. {count('fit')} bills for fitting, {count('holdout')} held back, {count('excluded')} left out.</p>
      {!!doc.holdout_seen_before.length && <p className="wb-warn">{seenWords(doc.holdout_seen_before)}</p>}
      <Progress job={doc} name="plan" path={path} server={server} onChange={again} />
      <details><summary>Use of every bill</summary><div className="fc-scroll op-tall" tabIndex={0} role="group" aria-label="Use of every bill"><table><thead><tr><th>Fuel</th><th>From</th><th>To</th><th>kWh</th><th>Use</th><th className="fc-left">Why</th></tr></thead>
        <tbody>{doc.split.map((s) => <tr key={s.id}><td>{fuelName(s.fuel)}</td><td>{s.start}</td><td>{s.end}</td><td>{s.kwh.toFixed(0)}</td><td>{s.use}</td><td className="fc-left">{s.reason}</td></tr>)}</tbody></table></div></details>
      <ul className="wb-findings" data-testid="op-parameters">{(a?.parameters ?? doc.parameters).map((p) => {
        const locked = p.status ? p.status === 'locked' : !!p.locked;
        return <li key={p.id} className={locked ? '' : 'op-free'}><b>{p.label}: {locked ? 'locked' : a ? 'may be fitted' : 'is being examined'}</b><span>{p.value == null ? 'not in the model' : `${n(p.value)} ${p.unit}, between ${n(p.low)} and ${n(p.high)}${p.assumed.length ? ` (assumed: ${p.assumed.join(', ').replaceAll('_', ' ')})` : ''}`}</span><small>{p.reason ?? p.locked}</small></li>;
      })}</ul>
      {!!alike.length && <p className="wb-warn">Hard to tell apart in these bills: {alike.map((p) => `${p.x.replaceAll('_', ' ')} and ${p.y.replaceAll('_', ' ')} (correlation ${p.r.toFixed(2)})`).join(', ')}.</p>}
      {doc.warnings.map((w) => <p key={w} className="wb-warn">{w}</p>)}
      {a?.timestep_check && <p className="wb-muted" data-testid="op-steps-check">Simulated with {a.timestep_check.used_per_hour} steps an hour, the model has {a.timestep_check.model_per_hour}. That changes the energy by {Object.entries(a.timestep_check.total_percent).map(([f, v]) => `${n(v, 2)} % (${fuelName(f).toLowerCase()})`).join(', ')}, and no bill by more than {n(a.timestep_check.largest_difference_in_bill_uncertainties, 2)} times its assumed uncertainty. A candidate keeps the step of the model.</p>}
      <h4>3. Fit</h4>
      {!a ? <p className="wb-muted">First the plan has to say what the bills can tell.</p> : !a.fit.length ? <p className="wb-warn">These bills determine none of the parameters, so there is nothing to fit. A new measurement is needed.</p>
        : doc.fit_id ? <FitShown server={server} id={doc.fit_id} round={round} onImport={onImport} />
          : <button type="button" disabled={!!busy} data-testid="op-fit" onClick={() => void run('fit', async () => { await server.request(`${path}/fit`, { method: 'POST' }); again(); })}>{busy ? 'Starting…' : `Fit ${a.fit.length === 1 ? 'one parameter' : `${a.fit.length} parameters`}`}</button>}
      <Problem failure={failure} />
    </>
  );
}

function FitShown({ server, id, round, onImport }: { server: TwinServer; id: string; round: string; onImport: () => void }) {
  const path = `/api/calibration/fits/${id}`, { doc, error, again } = useWork<Fit>(server, path, round), { busy, failure, run } = useJob();
  if (!doc) return <p className="wb-muted">{error || 'Reading the fit…'}</p>;
  const a = doc.answer;
  const worse = a ? Object.keys(a.scores).filter((f) => a.scores[f].improves_holdout === false) : [];
  const score = (s: Score) => <><b>{n(s.cvrmse_pct)} %</b><small>NMBE {n(s.nmbe_pct)} %, n {s.n}, p {s.p}{s.note ? `. ${s.note}` : ''}</small></>;
  return (
    <div data-testid="op-fit-result" className="op-fit">
      <Progress job={doc} name="fit" path={path} server={server} onChange={again} />
      {a && <>
        <div className="fc-scroll" tabIndex={0} role="group" aria-label="Fitted values"><table className="op-fitted"><thead><tr><th>Parameter</th><th>Before</th><th>After</th><th>Likely between, with the doubt about the locked values</th></tr></thead>
          <tbody>{a.parameters.map((p) => <tr key={p.id}><td>{p.id.replaceAll('_', ' ')}<small>{p.unit}</small>{p.at_bound && <b className="op-flag" data-testid="op-at-bound">at its {p.at_bound}est allowed value</b>}</td><td>{n(p.before)}</td><td>{n(p.after)}</td><td>{p.interval_95_with_locked ? p.interval_95_with_locked.map((v) => n(v)).join(' and ') : 'not known'}</td></tr>)}</tbody></table></div>
        <div className="fc-scroll" tabIndex={0} role="group" aria-label="Scores"><table className="op-scores"><thead><tr><th>CV(RMSE)</th><th>Held back, before</th><th>Held back, after</th><th>Fit, before</th><th>Fit, after</th><th>Better where it counts?</th></tr></thead>
          <tbody>{Object.entries(a.scores).map(([fuel, s]) => <tr key={fuel}><td>{fuelName(fuel)}</td><td>{score(s.holdout.before)}</td><td>{score(s.holdout.after)}</td><td>{score(s.fit.before)}</td><td>{score(s.fit.after)}</td><td>{s.improves_holdout == null ? 'not known' : s.improves_holdout ? 'yes' : 'no'}</td></tr>)}</tbody></table></div>
        {!!a.holdout_seen_before?.length && <p className="wb-warn" data-testid="op-seen">{seenWords(a.holdout_seen_before)}</p>}
        {worse.map((f) => <p key={f} className="wb-warn" data-testid="op-no-better"><b>{fuelName(f)} is not better on the held back bills.</b> The fit follows the fitted bills only, so these values are no improvement of the model.</p>)}
        {a.warnings.map((w) => <p key={w} className="wb-warn">{w}</p>)}
        <p>A good score on the held back bills shows that the energy is right. It does not show that a value is the true one.</p>
        <small>{a.statement}</small>
        {doc.candidate_id && doc.candidate_open === false && <p className="wb-muted" data-testid="op-candidate-gone">The candidate of this fit was published or discarded.</p>}
        {doc.candidate_id && doc.candidate_open !== false ? <p className="wb-ok" data-testid="op-candidate">A candidate waits. The active model did not change. <button type="button" className="wb-link" onClick={onImport}>Check and publish it</button></p>
          : <button type="button" disabled={!!busy} data-testid="op-make-candidate" onClick={() => void run('candidate', async () => { await server.request(`${path}/candidate`, { body: {} }); again(); })}>{busy ? 'Making it…' : 'Make a candidate'}</button>}
      </>}
      <Problem failure={failure} />
    </div>
  );
}
