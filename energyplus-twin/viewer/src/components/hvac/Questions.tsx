import { useEffect, useState } from 'react';
import type { TwinServer } from '../../lib/twinServer';
import { inUnit, inUnits } from '../../lib/units';
import { useUnits } from '../../lib/useUnits';
import { Problem, useDoc } from '../workbench/parts';
import { FlowDiagrams } from './FlowDiagram';

type State = 'attention' | 'unknown' | 'fine';
type Seen = { check: string; name: string; state: State; claim: string };
type Finding = Seen & { id: string; subject: string; evidence: { object: string; name: string | null; field: string; value: string; line: number | null; note: string }[]; exceptions: string[]; uncertainty: string; next_measurement: string; zones: string[]; run?: Seen | null };
type Doc = { sha256: string; findings: Finding[]; counts: Record<State, number>; run_only?: Seen[]; run_steps?: number; note: string; samples: string };
type Run = { run_id: string; model_sha256: string | null; step_index: number; created_at: string };

const CHECKS: Record<string, string> = {
  cold_supply: 'Heat for every room', operating_hours: 'Hours of operation', occupied_without_air: 'Air while somebody is there', heating_and_cooling: 'Heating and cooling at once', reheat_limit: 'Hot air from a terminal', air_flow_limits: 'Limits of a terminal', air_flow_balance: 'Air flows together',
  free_cooling: 'Free cooling', enable_schedule: 'Switching it', plant_flow: 'Water flow', plant_capacity: 'Capacity', curve_at_rating: 'Performance curves', peaks: 'Peaks',
};
const WORD: Record<State, string> = { attention: '⚠ Look at this', unknown: '? Not known', fine: '✓ Plausible' };

/** The diagrams and the questions of the active model, both with the same run or with none. */
export function AirAndWater({ server, onIdf }: { server: TwinServer; onIdf: () => void }) {
  const [run, setRun] = useState('');
  const [last, setLast] = useState<Record<string, number | null> | null>(null);
  const runs = useDoc<Run[]>(server, '/api/runs?limit=50');
  const active = useDoc<{ sha256: string }>(server, '/api/model/identity');
  const own = (runs.doc ?? []).filter((r) => r.model_sha256 && r.model_sha256 === active.doc?.sha256 && r.step_index > 0);
  useEffect(() => {
    setLast(null);
    if (!run) return;
    let off = false;
    server.sample(run).then((v) => { if (!off) setLast(v); }).catch(() => { /* the diagram then says that it has no values */ });
    return () => { off = true; };
  }, [run, server]);
  return (
    <>
      <label className="flow-run">Show with it{' '}
        <select value={run} onChange={(e) => setRun(e.target.value)} data-testid="questions-run"><option value="">no run, only the text of the model</option>{own.map((r) => <option key={r.run_id} value={r.run_id}>run {r.run_id.slice(0, 8)}, {r.step_index} steps</option>)}</select>
      </label>
      <FlowDiagrams server={server} onIdf={onIdf} sample={last} from={`the last minute of run ${run.slice(0, 8)}, simulated`} />
      <Questions server={server} run={run} />
    </>
  );
}

/** Questions about the HVAC. Design and run stay two separate statements. */
function Questions({ server, run }: { server: TwinServer; run: string }) {
  const { mode } = useUnits();
  const [all, setAll] = useState(false);
  const { doc, error, status, reload } = useDoc<Doc>(server, `/api/model/plausibility${run ? `?run_id=${run}` : ''}`);
  const say = (t: string) => inUnits(inUnit(t, mode), mode);
  if (status === 404) return null;
  const shown = doc?.findings.filter((f) => all || f.state !== 'fine' || (f.run && f.run.state !== 'fine')) ?? [];
  return (
    <section className="models-card" data-testid="questions">
      <h2>Is it plausible?</h2>
      <p className="wb-muted">Questions for an engineer. They change nothing and say nothing about a code.</p>
      <label><input type="checkbox" checked={all} onChange={(e) => setAll(e.target.checked)} /> also what is plausible</label>
      <Problem failure={error ? new Error(error) : null} onRetry={reload} />
      {!doc ? !error && <p role="status">Reading…</p> : (
        <>
          <p>{doc.counts.attention} to look at, {doc.counts.unknown} not known, {doc.counts.fine} plausible.</p>
          <ul className="ask">
            {shown.map((f) => (
              <li key={f.id} className={f.state} data-testid="question" data-state={f.state}>
                <b>{WORD[f.state]} · {CHECKS[f.check] ?? f.check}</b> · {f.name}
                <p>{say(f.claim)}</p>
                {f.run && <p><b>In the run ({WORD[f.run.state].slice(2).toLowerCase()}):</b> {say(f.run.claim)}</p>}
                {(f.evidence.length > 0 || f.exceptions.length > 0) && (
                  <details><summary>Evidence{f.exceptions.length ? ', what could excuse it' : ''}{f.next_measurement ? ' and what to measure' : ''}</summary>
                    <ul>{f.evidence.map((e, i) => <li key={i}>{e.object} <b>{e.name}</b>, {e.field}: {e.value}{e.line ? `, line ${e.line}` : ''}{e.note ? ` (${e.note})` : ''}</li>)}</ul>
                    {f.exceptions.length > 0 && <p>It can be right: {f.exceptions.join('. ')}.</p>}
                    {f.uncertainty && <p>{f.uncertainty}</p>}
                    {f.next_measurement && <p><b>Measure next:</b> {f.next_measurement}.</p>}
                  </details>
                )}
              </li>
            ))}
            {(doc.run_only ?? []).map((f) => <li key={`${f.check} ${f.name}`} className={f.state}><b>In the run · {CHECKS[f.check] ?? f.check}</b> · {f.name}<p>{say(f.claim)}</p></li>)}
          </ul>
          <p className="wb-muted">{doc.note} For the text, {doc.samples}.</p>
        </>
      )}
    </section>
  );
}
