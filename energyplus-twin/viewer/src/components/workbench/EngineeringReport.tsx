import { useCallback, useEffect, useState } from 'react';
import type { TwinServer } from '../../lib/twinServer';
import { Problem, useDoc, useJob } from './parts';

type Step = {
  id: string; kind: 'method' | 'numerics' | 'hvac' | 'calibration'; decision: 'leave' | 'try_in_a_copy' | 'ask'; reason: string; objects: { id: string | null; object: string; name: string | null; line: number | null }[]; more_objects: number;
  evidence: { object: string; name: string | null; line: number | null; field?: string | null; value?: unknown; note?: string }[]; confidence: { level: string; why: string }; engine: { version: string; basis: string }; assumptions: string[]; units: string | null; references: string[];
  proposed_change: { changes: { id: string; value: unknown }[] } | null; prerequisites: string[]; rollback: string; proof_of_effect: { experiment: { route: string; note?: string } | null; look_at: string } | null; leave_alone_when: string;
};
type Report = { format: string; sha256: string; kinds: Record<string, string>; decisions: Record<Step['decision'], string>; counts: Record<Step['decision'], number>; steps: Step[]; never: string[] };
type Moved = Record<string, { difference_kwh?: number | null; difference_w?: number | null }>;
type Case = { steps_per_hour: number; state: string; verdict?: 'alike' | 'different' | 'not enough'; from_source?: { energy: Moved; peak: Moved; zone_k: null | { rmse: number; worst_zone: string }; unmet_h?: Record<string, { zone_hours: number } | null> }; convergence_messages?: string[]; fuels_kwh?: Record<string, number>; peak_w?: Record<string, number>; runtime_s?: number; memory_mb?: number | null; error?: string };
type Study = { id: string; kind: string; state: string; error: string | null; done: number; total: number; model_sha256: string; result: null | { source_steps: number; says: string[]; not_tested: string[]; window_minutes: number; limits: { energy_pct: number; peak_pct: number; zone_k?: number }; groups: { period: string; group: 'fixed' | 'resized'; usable?: boolean; cases: Case[] }[] } };

const NAME: Record<string, string> = {
  conduction_ctf: 'Heat through layers: transfer functions', conduction_condfd: 'Heat through layers: finite differences', moisture_empd: 'Moisture near the surface', moisture_hamt: 'Heat and moisture in all layers', convection_inside: 'Convection inside', convection_outside: 'Convection outside',
  solar_distribution: 'Where the sun falls', zone_air_integration: 'Zone air in time', zone_timestep: 'Time step', sizing_timestep: 'Time step and sizes', calibration_inputs: 'What measurements can determine',
};
const WORD: Record<Step['decision'], string> = { leave: 'Leave it alone', try_in_a_copy: 'Try in a copy', ask: 'Ask first' };
const KIND: Record<Step['kind'], string> = { method: 'Method', numerics: 'Steps', hvac: 'Equipment', calibration: 'Calibration' };
const LIVE = ['queued', 'running'];
const nameOf = (s: Step) => NAME[s.id] ?? s.id.replace(/\/.*:/, ': ').replace(/_/g, ' ');

/** Every step in one form. The same document goes to an AI; nothing here changes the model. */
export function EngineeringReport({ server }: { server: TwinServer }) {
  const [study, setStudy] = useState<Study | null>(null);
  const known = study?.state === 'done' ? study.id : '';
  const { doc, error, status, reload } = useDoc<Report>(server, `/api/model/engineering-report${known ? `?experiment_id=${known}` : ''}`);
  const { busy, failure, run } = useJob();
  const look = useCallback(async (id?: string) => {
    const all = (await server.request<{ experiments: Study[] }>('/api/experiments')).experiments.filter((e) => e.kind === 'timesteps');
    const key = id ?? all.at(-1)?.id;
    if (key) setStudy(await server.request<Study>(`/api/experiments/${key}`));
  }, [server]);
  useEffect(() => void look().catch(() => undefined), [look]);
  const active = study && LIVE.includes(study.state) ? study.id : '';
  useEffect(() => {
    if (!active) return;
    const t = setInterval(() => void look(active).catch(() => undefined), 1500);
    return () => clearInterval(t);
  }, [active, look]);
  if (status === 404) return <p className="wb-muted">This server is older and has no engineering report.</p>;
  if (status === 422 && known) return <p className="wb-warn">The last comparison of time steps belongs to another model. <button type="button" onClick={() => setStudy(null)}>Report without it</button></p>;
  if (!doc) return error ? <p className="wb-warn" role="alert">{error} <button type="button" onClick={reload}>Retry</button></p> : <p role="status">Reading the model…</p>;
  return (
    <div className="wb-plain eng" data-testid="engineering-report">
      <div className="wb-values">
        {(['ask', 'try_in_a_copy', 'leave'] as const).map((d) => <div key={d}><b>{doc.counts[d]}</b> {WORD[d].toLowerCase()}</div>)}
        <button type="button" data-testid="eng-save" onClick={() => {
          const url = URL.createObjectURL(new Blob([JSON.stringify(doc, null, 1)], { type: 'application/json' }));
          Object.assign(document.createElement('a'), { href: url, download: `engineering-${doc.sha256.slice(0, 12)}.json` }).click();
          setTimeout(() => URL.revokeObjectURL(url), 10000);
        }}>Save for an AI (JSON)</button>
        <button type="button" disabled={!!busy || !!active} data-testid="eng-steps" onClick={() => void run('start', async () => { await look((await server.request<Study>('/api/experiments/timesteps', { body: { steps: [6, 60] }, timeoutMs: 60000 })).id); })}>{active ? `Comparing time steps, ${study!.done} of ${study!.total}…` : 'Compare time steps'}</button>
        {active && <button type="button" onClick={() => void run('stop', async () => { await server.request(`/api/experiments/${active}`, { method: 'DELETE' }); await look(active); })}>Cancel</button>}
      </div>
      <Problem failure={failure} />
      {study?.error && <p className="wb-bad" role="alert">{study.error}</p>}
      {study?.result && <Steps r={study.result} />}
      {(['ask', 'try_in_a_copy', 'leave'] as const).map((d) => doc.counts[d] > 0 && (
        <details key={d} open={d !== 'leave'} className="wb-box" data-testid={`eng-${d}`}><summary><b>{WORD[d]}</b> <span className="wb-muted">{doc.counts[d]}, {doc.decisions[d]}</span></summary>
          {doc.steps.filter((s) => s.decision === d).map((s) => (
            <details key={s.id} className="eng-step"><summary><span className="eng-kind">{KIND[s.kind]}</span> <b>{nameOf(s)}</b> {s.reason}</summary>
              <dl>
                <dt>Sure</dt><dd>{s.confidence.level}. {s.confidence.why.replace(/\.$/, '')}. {s.engine.basis}</dd>
                {s.objects.length > 0 && <><dt>Objects</dt><dd>{s.objects.slice(0, 8).map((o) => `${o.object}${o.name ? ` ${o.name}` : ''}${o.line ? ` (line ${o.line})` : ''}`).join(', ')}{s.objects.length + s.more_objects > 8 ? ` and ${s.objects.length + s.more_objects - 8} more` : ''}</dd></>}
                {s.assumptions.length > 0 && <><dt>Taken for granted</dt><dd>{s.assumptions.map((a) => a.replace(/\.$/, '')).join('. ')}</dd></>}
                {s.proposed_change && <><dt>Change to try</dt><dd>{s.proposed_change.changes.map((c) => `${c.id}: ${c.value}`).join(', ')}. Use the settings above; they make a copy first.</dd></>}
                {s.prerequisites.length > 0 && <><dt>Needed first</dt><dd>{s.prerequisites.join('; ')}</dd></>}
                {s.proof_of_effect && <><dt>What would prove it</dt><dd>{s.proof_of_effect.look_at}</dd></>}
                <dt>Leave it when</dt><dd>{s.leave_alone_when}</dd>
                <dt>Way back</dt><dd>{s.rollback}</dd>
                {s.references.length > 0 && <><dt>Source</dt><dd>{s.references.join('; ')}</dd></>}
              </dl>
            </details>
          ))}
        </details>
      ))}
    </div>
  );
}

function Steps({ r }: { r: NonNullable<Study['result']> }) {
  const n = (v: number | null | undefined, digits = 0) => (v == null ? '—' : v.toFixed(digits));
  const fuels = [...new Set(r.groups.flatMap((g) => g.cases.flatMap((c) => Object.keys(c.fuels_kwh ?? {}))))];
  const signed = (v: number | null | undefined, digits: number) => (v == null ? '' : ` (${v > 0 ? '+' : ''}${v.toFixed(digits)})`);
  const occupied = (c: Case) => { const u = c.from_source?.unmet_h, rows = [u?.heating_occupied, u?.cooling_occupied].filter((x) => !!x); return rows.length ? rows.reduce((a, x) => a + x!.zone_hours, 0) : null; };
  const verdict = (c: Case, usable = true) => (c.steps_per_hour === r.source_steps ? '' : c.state !== 'done' ? 'failed' : !usable ? 'proves nothing' : { alike: 'below the limits', different: 'above a limit', 'not enough': 'not everything was compared' }[c.verdict ?? 'not enough']);
  return (
    <section className="wb-box" data-testid="eng-timesteps">
      <h4>Time steps compared</h4>
      <ul>{r.says.map((s) => <li key={s}>{s}</li>)}</ul>
      <details><summary>Numbers</summary><div className="wb-scroll"><table><thead><tr><th>Days</th><th>Equipment</th><th>Steps per hour</th>{fuels.map((f) => <th key={f}>{f.replace(/_/g, ' ')}, kWh</th>)}<th>Peak electricity, kW</th><th>Rooms, K RMS</th><th>Change of occupied hours off setpoint</th><th>Trouble to converge</th><th>Verdict</th><th>Computed in, s</th><th>Memory, MB</th></tr></thead>
        <tbody>{r.groups.flatMap((g) => g.cases.map((c) => <tr key={`${g.period}${g.group}${c.steps_per_hour}`}><td>{g.period}</td><td>{g.group === 'fixed' ? 'the same sizes' : 'sized again'}</td><td>{c.steps_per_hour}{c.steps_per_hour === r.source_steps ? ' (model)' : ''}</td>{fuels.map((f) => <td key={f}>{n(c.fuels_kwh?.[f], 1)}{signed(c.from_source?.energy[f]?.difference_kwh, 1)}</td>)}<td>{n(c.peak_w?.electricity == null ? null : c.peak_w.electricity / 1000, 2)}{signed(c.from_source?.peak.electricity?.difference_w == null ? null : c.from_source.peak.electricity.difference_w / 1000, 2)}</td><td>{n(c.from_source?.zone_k?.rmse, 2)}</td><td>{n(occupied(c), 1)}</td><td>{n(c.convergence_messages?.length)}</td><td>{verdict(c, g.usable)}</td><td>{n(c.runtime_s, 1)}</td><td>{n(c.memory_mb)}</td></tr>))}</tbody></table></div></details>
      <small>In brackets: the change from the time step of the model. Peaks are means over {r.window_minutes} minutes in every case. Screening limits of this service, from no standard: {r.limits.energy_pct} % of each fuel, {r.limits.peak_pct} % of a peak{r.limits.zone_k ? `, ${r.limits.zone_k} K RMS in the worst room` : ''}. Not tested: {r.not_tested.join('; ')}. A finer step is not more measured. Never choose a step because a bill then fits better.</small>
    </section>
  );
}
