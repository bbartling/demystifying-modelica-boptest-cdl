import { useCallback, useEffect, useState } from 'react';
import { type Contract, gateText } from '../lib/contract';
import type { TwinServer } from '../lib/twinServer';
import { signed } from '../lib/twinView';
import { Problem, useDoc, useJob } from './workbench/parts';

type Score = { nmbe_pct: number; cvrmse_pct: number; pass: boolean };
type Engine = { version: string; build: string | null };
export type Preview = { possible: false; why: string; next: string | null } | {
  possible: true; import_id: string; preview_sha256: string; model_is_active: boolean; repeats_before: number; open: string | null; steps_per_hour: number;
  model: { sha256: string; file: string }; engine: { now: Engine; at_the_check: Engine; same: boolean };
  weather: { file: string; sha256: string; from: string; station: string | null; typical_year: boolean };
  calendar: { start: string; end: string; first_day: string; note: string }; schedules: { count: number; sha256: string };
  target: { fuel: string; months: number[]; sha256: string; fitted_parameters: number; checked_at: string; came_from: string; used_for_fitting: string };
  stored_score: Score & { checked_at: string }; cost: { seconds: number | null; basis: string; note: string };
};
export type Repeat = {
  repeat_id: string; created_at: string; state: string; error: string | null; progress: null | { days_done: number; of: number; stopping: boolean };
  answer: null | { score: Score; largest_month_difference_kwh: number; repeats_the_stored_year: boolean; runtime_s: number; computed_at: string; modeled_kwh: number[]; measured_kwh: number[]; stored_modeled_kwh: number[]; sha256: string };
};
const LIVE = ['queued', 'running'];
const when = (t: string) => new Date(t).toLocaleString();
const scoreText = (s: Score) => `NMBE ${signed(s.nmbe_pct, 2)} %, CV(RMSE) ${s.cvrmse_pct.toFixed(2)} %, ${s.pass ? 'within the limits' : 'above a limit'}`;

/** Repeats the checked year of the import that the active model came from. The stored check never changes by it. */
export function RepeatYear({ server, contract, where }: { server: TwinServer; contract: Contract; where: string }) {
  const closed = gateText(contract, 'repeat', where);
  const { doc, error } = useDoc<{ facts: { imports: { import_id: string; kind: string }[] } }>(server, closed ? null : '/api/calibration/start');
  const id = doc?.facts.imports.filter((i) => i.kind === 'calibrated').pop()?.import_id;
  if (closed) return <p>{closed}</p>;
  if (error) return <p className="bad">{error}</p>;
  if (!doc) return <p>Reading…</p>;
  if (!id) return <p data-testid="repeat-none">The active model did not come here as a calibrated import, so there is no such year.</p>;
  return <OfImport server={server} id={id} />;
}

function OfImport({ server, id }: { server: TwinServer; id: string }) {
  const [plan, setPlan] = useState<Preview | null>(null);
  const [rows, setRows] = useState<Repeat[]>([]);
  const { busy, failure, run } = useJob();
  const read = useCallback(async () => setRows((await server.request<{ repeats: Repeat[] }>(`/api/calibration/repeats?import_id=${id}`)).repeats), [server, id]);
  useEffect(() => { setPlan(null); void read().catch(() => undefined); }, [read]);
  const active = rows.find((r) => LIVE.includes(r.state));
  useEffect(() => {
    if (!active) return;
    const t = setInterval(() => void read().catch(() => undefined), 1000);
    return () => clearInterval(t);
  }, [active?.repeat_id, read]); // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <div data-testid="repeat-year">
      <button type="button" data-testid="repeat-look" disabled={!!busy || !!active} onClick={() => void run('look', async () => setPlan(await server.request<Preview>(`/api/calibration/imports/${id}/repeat`)))}>{busy === 'look' ? 'Looking…' : 'Look at what would run'}</button>
      <Problem failure={failure} />
      {plan && !active && <Inputs plan={plan} busy={!!busy} onStart={() => void run('start', async () => { if (plan.possible) await server.request(`/api/calibration/imports/${id}/repeat`, { body: { preview_sha256: plan.preview_sha256 } }); setPlan(null); await read(); })} onClose={() => setPlan(null)} />}
      {active && <p role="status" data-testid="repeat-progress">{active.state === 'queued' ? 'Waiting for another simulation…' : `EnergyPlus has simulated ${active.progress?.days_done ?? 0} of 365 days.`} <button type="button" disabled={!!busy || active.progress?.stopping} onClick={() => void run('stop', async () => { await server.request(`/api/calibration/repeats/${active.repeat_id}`, { method: 'DELETE' }); await read(); })}>Cancel</button></p>}
      <Repeats rows={rows.filter((r) => !LIVE.includes(r.state))} />
    </div>
  );
}

export function Inputs({ plan, busy, onStart, onClose }: { plan: Preview; busy: boolean; onStart: () => void; onClose: () => void }) {
  if (!plan.possible) return <p role="status" data-testid="repeat-not">It can not be repeated: {plan.why}.{plan.next && <> <code>{plan.next}</code></>}</p>;
  const t = plan.target, sum = t.months.reduce((a, b) => a + b, 0);
  return (
    <div data-testid="repeat-preview">
      <dl className="fresh-facts">
        <dt>Model</dt><dd>{plan.model.file} <code>{plan.model.sha256.slice(0, 12)}</code>{plan.model_is_active ? ', the active one' : ', not the active one'}</dd>
        <dt>Engine</dt><dd>EnergyPlus {plan.engine.now.version}{plan.engine.same ? ', as at the check' : <b> – the check used {plan.engine.at_the_check.version}{plan.engine.at_the_check.version === plan.engine.now.version ? ' of another build' : ''}</b>}</dd>
        <dt>Weather</dt><dd>{plan.weather.station ?? plan.weather.file} <code>{plan.weather.sha256.slice(0, 12)}</code>, from {plan.weather.from}{plan.weather.typical_year && '. A typical year, not the weather of the bills'}</dd>
        <dt>Calendar</dt><dd>{plan.calendar.start} to {plan.calendar.end}, begins on a {plan.calendar.first_day}. {plan.calendar.note}.</dd>
        <dt>Schedules</dt><dd>{plan.schedules.count} in the model <code>{plan.schedules.sha256.slice(0, 12)}</code></dd>
        <dt>Time step</dt><dd>{plan.steps_per_hour} an hour</dd>
        <dt>Measured values</dt><dd>12 months of {t.fuel.replace('_', ' ')}, {Math.round(sum).toLocaleString('en-US')} kWh, <code>{t.sha256.slice(0, 12)}</code>. They came from {t.came_from} on {when(t.checked_at)}. Whether the model was fitted to them: <b>{t.used_for_fitting}</b>.</dd>
        <dt>Cost</dt><dd>{plan.cost.seconds === null ? 'Time not measured yet' : `About ${Math.round(plan.cost.seconds)} s`} ({plan.cost.basis}). {plan.cost.note}.</dd>
      </dl>
      <p>The stored score stays: {scoreText(plan.stored_score)}, from {when(plan.stored_score.checked_at)}.</p>
      <button type="button" data-testid="repeat-start" disabled={busy || !!plan.open} onClick={onStart}>{busy ? 'Starting…' : 'Simulate this year'}</button> <button type="button" onClick={onClose}>Close</button>
    </div>
  );
}

export function Repeats({ rows }: { rows: Repeat[] }) {
  if (!rows.length) return <p>Never repeated on this server.</p>;
  return (
    <ul data-testid="repeat-list">{[...rows].reverse().map((r) => (
      <li key={r.repeat_id}>{when(r.created_at)}: {r.answer ? <>
        <b className={r.answer.repeats_the_stored_year ? 'good' : 'bad'}>{r.answer.repeats_the_stored_year ? 'Every month is the same as in the stored check.' : `Not the same as the stored check. The largest difference in a month is ${r.answer.largest_month_difference_kwh} kWh.`}</b>{' '}
        Fresh repeat: {scoreText(r.answer.score)}. {r.answer.runtime_s.toFixed(0)} s. This shows that the result can be repeated. It is no check with bills that a fit did not see.
        <details><summary>Months, kWh</summary><div className="fresh-scroll"><table><thead><tr><th />{r.answer.measured_kwh.map((_, i) => <th key={i}>{i + 1}</th>)}</tr></thead>
          <tbody>{([['Measured', r.answer.measured_kwh], ['Stored check', r.answer.stored_modeled_kwh], ['Fresh repeat', r.answer.modeled_kwh]] as const).map(([n, v]) => <tr key={n}><th>{n}</th>{v.map((x, i) => <td key={i}>{x.toFixed(1)}</td>)}</tr>)}</tbody></table></div></details>
      </> : <>{r.state === 'cancelled' ? 'Cancelled. There is no result.' : r.state === 'interrupted' ? 'Stopped before its end. There is no result.' : `Failed: ${r.error}`}</>}</li>))}
    </ul>
  );
}
