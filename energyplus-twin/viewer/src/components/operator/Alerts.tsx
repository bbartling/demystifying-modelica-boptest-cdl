import { useState } from 'react';
import { CLAIM, clock, type Forecast, type ForecastRow, type Graph } from '../../lib/forecast';
import { ageOf, coverageOf, deviationOf, healthyChoices, type NotJudged, reallyEnded, nameOf, type Reference, referencesFor } from '../../lib/operator';
import type { TwinServer } from '../../lib/twinServer';
import { inUnits } from '../../lib/units';
import { useUnits } from '../../lib/useUnits';
import { Problem, useJob } from '../workbench/parts';
import { useKept } from './useKept';

type Reading = { point: string; minute: number; target: string; value: number; unit: string | null; simulated: number | null; event: string; receipt: string; receipt_assumed?: boolean };
export type Event = {
  id: string; point: string; kind: string; test: string; receipt_assumed?: boolean; sign: number; largest: number; limit: number; from: string; from_minute: number; alarm: string; alarm_minute: number; alarm_at: string; end: string; closed: string | null; closed_at: string | null;
  links: { forecast_id: string; chain: string; evidence: string; model: { sha256: string; version_id: string; revision: number | null }; weather: { file_sha256: string; observed: Record<string, { point: string; event?: string; value?: number; rule?: string }> }; zones: string[]; equipment: string[] };
  readings: Reading[]; excluded: { point: string; from_minute: number; to_minute: number; from: string; to: string; reason: string }[]; basis: { claim: Forecast['claim']; origin: string; availability: string };
};
type Events = { note: string; events: Event[]; next_cursor: string | null; judged: Record<string, number>; not_judged?: NotJudged[]; complete: boolean; stored_minutes: number };
type Cause = { cause: string | null; points: string[]; event_ids: string[]; why: string; possible: string[]; next_measurement: string | null; decided_at: string; witnesses: { point: string; evidence: string; has_event: boolean; zones: string[]; equipment: string[] }[] };
type Diagnosis = { decided_at: string | null; diagnoses: Cause[]; complete: boolean };

const weatherName = (n: string) => n.replace(/_(c|pct|w_m2|m_s|deg)$/, '').replaceAll('_', ' ');
const WEATHER_UNIT: Record<string, string> = { c: 'degC', pct: '%', w_m2: 'W/m²', m_s: 'm/s', deg: '°' };
const weatherUnit = (n: string) => WEATHER_UNIT[Object.keys(WEATHER_UNIT).find((k) => n.endsWith(`_${k}`)) ?? ''] ?? null;

type Props = { server: TwinServer; row: ForecastRow; graph: Graph | null; round: string; all: ForecastRow[]; reference: string; alert: string; onReference: (id: string) => void; onAlert: (e: Event | null) => void; onShow: () => void };

export function Alerts({ server, row, graph, round, all, reference, alert, onReference, onAlert, onShow }: Props) {
  const [added, setAdded] = useState(0);
  const { doc, error, loading } = useKept<{ references: Reference[] }>(server, '/api/diagnosis/references', `${round} ${added}`);
  if (error && !doc) return <p className="wb-warn">The healthy days could not be read, so no alarm can be given. {error}</p>;
  if (loading || !doc) return <p className="wb-muted" role="status">Reading the healthy days…</p>;
  const { usable, refused } = referencesFor(doc.references, row), chosen = usable.find((r) => r.reference_id === reference) ?? usable.at(-1);
  return (
    <>
      <p className="wb-warn" data-testid="op-no-proof">A deviation is no proof of a fault.</p>
      {chosen ? (
        <label className="wb-pick">Compared with these healthy days
          <select value={chosen.reference_id} data-testid="op-reference" onChange={(e) => onReference(e.target.value)}>{usable.map((r) => <option key={r.reference_id} value={r.reference_id}>{r.title} ({r.forecasts.length} days)</option>)}</select>
        </label>
      ) : (
        <div className="wb-warn" data-testid="op-no-reference"><b>No alarms, because nothing says what is normal.</b> Missing: at least two finished forecasts of days that a person found healthy, with this same model.
          {refused.map(({ reference: r, why }) => <small key={r.reference_id}>“{r.title}” can not be used: {why}.</small>)}</div>
      )}
      {chosen && <small>Named healthy: “{chosen.checked_by_note}”. Days: {chosen.forecasts.map((f) => clock(f.first_issue_at, row.tz).replace(/,.*/, '')).join(', ')}.</small>}
      {chosen?.warning && <p className="wb-warn" data-testid="op-few-days">{chosen.warning}</p>}
      {chosen && <ul className="op-events" data-testid="op-events"><EventPage server={server} row={row} graph={graph} round={round} reference={chosen.reference_id} cursor="" alert={alert} onAlert={onAlert} onShow={onShow} /></ul>}
      {chosen && <Diagnoses key={chosen.reference_id} server={server} row={row} graph={graph} round={round} reference={chosen.reference_id} />}
      <NameHealthy server={server} row={row} all={all} open={!chosen} onNamed={(id) => { setAdded((n) => n + 1); onReference(id); }} />
    </>
  );
}

type PageProps = Pick<Props, 'server' | 'row' | 'graph' | 'round' | 'alert' | 'onAlert' | 'onShow'> & { reference: string; cursor: string };
function EventPage(p: PageProps) {
  const { mode } = useUnits();
  const { doc, error, loading } = useKept<Events>(p.server, `/api/forecasts/${p.row.forecast_id}/events?reference=${p.reference}${p.cursor ? `&cursor=${encodeURIComponent(p.cursor)}` : ''}`, p.round);
  const [more, setMore] = useState(false);
  if (loading) return <li className="wb-muted" role="status">Comparing with the healthy days…</li>;
  if (!doc) return <li className="wb-warn">{error}</li>;
  return (
    <>
      {!p.cursor && <Coverage doc={doc} />}
      {doc.events.map((e) => {
        const open = e.id === p.alert, unit = e.readings[0]?.unit ?? null, where = e.links.zones.length === 1 && p.graph ? nameOf(p.graph, e.links.zones[0]) : '';
        return (
          <li key={e.id}>
            <button type="button" aria-expanded={open} data-testid="op-event" data-id={e.id} onClick={() => p.onAlert(open ? null : e)}>
              <b>{e.point}{where && `, ${where}`}</b><span>{deviationOf(e, unit, mode).words}: {deviationOf(e, unit, mode).size}</span><small>{clock(e.alarm, p.row.tz)} · {!e.closed ? 'still open' : reallyEnded(e.closed) ? `ended ${clock(e.end, p.row.tz)}` : `followed until ${clock(e.end, p.row.tz)}, then not judged`}</small>
            </button>
            {open && <EventDetail event={e} row={p.row} graph={p.graph} unit={unit} diagnosis={`/api/forecasts/${p.row.forecast_id}/diagnosis?reference=${p.reference}`} server={p.server} round={p.round} onShow={p.onShow} />}
          </li>
        );
      })}
      {doc.next_cursor && (more ? <EventPage {...p} cursor={doc.next_cursor} /> : <li><button type="button" onClick={() => setMore(true)}>More events</button></li>)}
    </>
  );
}

function Coverage({ doc }: { doc: Events }) {
  const { points, none } = coverageOf(doc.judged, doc.not_judged);
  return (
    <>
      {none ? <li className="wb-warn" data-testid="op-not-judged"><b>Nothing could be judged on this day.</b> No alarm says nothing here.</li>
        : !doc.events.length && <li className="wb-muted" data-testid="op-quiet">No deviation in the minutes that could be judged.</li>}
      {!!points.length && (
        <li><details open={!doc.events.length} data-testid="op-coverage"><summary>{points.length === 1 ? 'One point was' : `${points.length} points were`} judged for less than half of the day</summary>
          <ul className="wb-findings">{points.map((q) => <li key={q.point}>{q.point}: {Math.round(100 * q.share)} % judged{q.why && `. Mostly: ${q.why}`}</li>)}</ul></details></li>
      )}
    </>
  );
}

function EventDetail({ event: e, row, graph, unit, diagnosis, server, round, onShow }: { event: Event; row: ForecastRow; graph: Graph | null; unit: string | null; diagnosis: string; server: TwinServer; round: string; onShow: () => void }) {
  const { mode, num } = useUnits();
  const { doc } = useKept<Diagnosis>(server, diagnosis, round);
  const tz = row.tz, cause = doc?.diagnoses.find((c) => c.event_ids.includes(e.id));
  return (
    <div className="op-event" data-testid="op-event-detail">
      <button type="button" data-testid="op-show-minute" onClick={onShow}>Show the alarm minute and its evidence</button>
      <dl>
        <dt>Alarm</dt><dd>Minute {e.alarm_minute}, {clock(e.alarm, tz)}. {e.receipt_assumed ? 'The recording does not say when its readings arrived.' : `All its readings had arrived at ${clock(e.alarm_at, tz)}.`}</dd>
        <dt>Size</dt><dd>{deviationOf(e, unit, mode).size}. Healthy days allow {deviationOf(e, unit, mode).allowed}.</dd>
        <dt>State</dt><dd>{e.closed ? `${e.closed.replace(/\d{4}-\d\d-\d\dT\S+/, (t) => clock(t, tz))}` : 'open at the last stored minute'}</dd>
        <dt>Forecast</dt><dd>{row.title || 'without a name'}, <code>{e.links.forecast_id.slice(0, 8)}</code>. {CLAIM[e.basis.claim]}, issued, {e.basis.origin === 'synthetic' ? 'made data' : 'measured data'}, arrival times {e.basis.availability}.</dd>
        <dt>Model</dt><dd><code>{e.links.model.version_id}</code>{e.links.model.revision == null ? '' : `, revision ${e.links.model.revision}`}</dd>
        <dt>Weather</dt><dd>{Object.entries(e.links.weather.observed).map(([n, w]) => `${weatherName(n)} ${num(w.value, weatherUnit(n), 1)} (${w.point}${w.event ? `, ${clock(w.event, tz)}` : ''})`).join(', ') || 'nothing measured'}. File <code>{e.links.weather.file_sha256.slice(0, 12)}</code></dd>
        <dt>Equipment</dt><dd>{e.links.equipment.map((id) => (graph ? nameOf(graph, id) : id)).join(', ') || 'none named'}</dd>
      </dl>
      <details><summary>{e.readings.length} readings used</summary>
        <div className="fc-scroll op-tall" tabIndex={0} role="group" aria-label="Readings used"><table><thead><tr><th>Point</th><th>Read at</th><th>Arrived</th><th>Reading</th><th>Physics alone</th></tr></thead>
          <tbody>{e.readings.map((r) => <tr key={r.point + r.event}><td>{r.point}</td><td>{clock(r.event, tz)}</td><td>{r.receipt_assumed ? 'assumed' : `${((Date.parse(r.receipt) - Date.parse(r.event)) / 1000).toFixed(0)} s later`}</td><td>{num(r.value, r.unit)}</td><td>{num(r.simulated, r.unit)}</td></tr>)}</tbody></table></div></details>
      <details open={!!e.excluded.length}><summary>{e.excluded.length ? `${e.excluded.length} ${e.excluded.length === 1 ? 'interval' : 'intervals'} left out` : 'No interval was left out'}</summary>
        <ul className="wb-findings">{e.excluded.map((x) => <li key={x.point + x.from_minute}>{x.point}, {clock(x.from, tz)}{x.to_minute > x.from_minute ? ` to ${clock(x.to, tz)}` : ''}: {x.reason}</li>)}</ul></details>
      {cause ? (
        <div className="op-later"><b>From the review of the whole day, not known at the alarm</b>
          <p>Witnesses: {cause.witnesses.map((w) => `${w.point} ${w.evidence}`).join('; ')}.</p>
          <p data-testid="op-next">Next measurement: {cause.next_measurement ?? 'none is suggested.'}</p></div>
      ) : <small>{doc ? 'The review of the whole day says nothing about this event.' : 'Witnesses and the next measurement come with the review of the whole day.'}</small>}
    </div>
  );
}

function Diagnoses({ server, row, graph, round, reference }: { server: TwinServer; row: ForecastRow; graph: Graph | null; round: string; reference: string }) {
  const { mode } = useUnits();
  const { doc, error, loading } = useKept<Diagnosis>(server, `/api/forecasts/${row.forecast_id}/diagnosis?reference=${reference}`, round);
  return (
    <section className="op-review" data-testid="op-diagnosis">
      <h4>Looking back over the whole day</h4>
      <small>A review made afterwards{doc?.decided_at ? `, with everything that had arrived by ${clock(doc.decided_at, row.tz)}` : ''}. It is no alarm: nobody could have known this at the time.</small>
      {loading && <p className="wb-muted" role="status">Reviewing the day…</p>}
      {error && !doc && <p className="wb-warn">{error}</p>}
      {doc && !doc.diagnoses.length && <p className="wb-muted">No deviation was found in the judged minutes, so there is nothing to explain.</p>}
      {doc?.diagnoses.map((c) => (
        <article key={c.points.join() + c.event_ids[0]}>
          <b>{c.points.join(', ')}: {c.cause ? `the measurements support “${c.cause}”` : 'the cause can not be told'}</b>
          <p>{inUnits(c.why, mode)}</p>
          {!!c.possible.length && <p>Possible: {c.possible.join(', ')}.</p>}
          <p>Witnesses: {c.witnesses.map((w) => `${w.point} ${w.evidence}${w.zones.length === 1 && graph ? ` (${nameOf(graph, w.zones[0])})` : ''}`).join('; ') || 'none'}.</p>
          {c.next_measurement && <p><b>Measure next:</b> {c.next_measurement}</p>}
        </article>
      ))}
    </section>
  );
}

function NameHealthy({ server, row, all, open, onNamed }: { server: TwinServer; row: ForecastRow; all: ForecastRow[]; open: boolean; onNamed: (id: string) => void }) {
  const [picked, setPicked] = useState<string[]>([]);
  const [title, setTitle] = useState('');
  const [note, setNote] = useState('');
  const { busy, failure, run } = useJob();
  const choices = healthyChoices(all, row), used = picked.filter((id) => choices.some((c) => c.forecast_id === id));
  return (
    <details className="op-name" open={open || undefined} data-testid="op-name-healthy">
      <summary>Name healthy days</summary>
      {choices.length < 2 ? <p className="wb-muted">There {choices.length ? 'is 1 other finished forecast' : 'is no other finished forecast'} with this model. Two are needed, so make forecasts of healthy days first, on the Forecast page.</p> : (
        <form onSubmit={(e) => { e.preventDefault(); void run('name', async () => onNamed((await server.request<Reference>('/api/diagnosis/references', { body: { title, forecast_ids: used, checked_by_note: note }, timeoutMs: 120000 })).reference_id)); }}>
          <fieldset><legend>Days on which a person found the building healthy</legend>
            {choices.map((f) => <label key={f.forecast_id} className="wb-choice"><input type="checkbox" checked={picked.includes(f.forecast_id)} onChange={(e) => setPicked((p) => (e.target.checked ? [...p, f.forecast_id] : p.filter((x) => x !== f.forecast_id)))} /><span>{clock(f.first_issue_at, f.tz)}, {f.title || f.forecast_id.slice(0, 8)} <small>stored {ageOf(f.created_at, Date.now())}</small></span></label>)}</fieldset>
          <label>Name<input value={title} required maxLength={200} data-testid="op-ref-title" onChange={(e) => setTitle(e.target.value)} /></label>
          <label>Who found them healthy, and how<input value={note} required minLength={3} maxLength={2000} data-testid="op-ref-note" onChange={(e) => setNote(e.target.value)} /></label>
          <button type="submit" disabled={used.length < 2 || !!busy} data-testid="op-ref-save">{busy ? 'Learning what is normal…' : `Learn from ${used.length} days`}</button>
          <small>The limits are learned once and stay as they are.</small>
          <Problem failure={failure} />
        </form>
      )}
    </details>
  );
}
