import { ScoreBadge } from '../ScoreBadge';
import type { Score } from '../../lib/identity';
import { useEffect, useState } from 'react';
import { show, short } from '../../lib/physics';
import type { Run, TwinServer } from '../../lib/twinServer';
import { Problem, useDoc, useJob, when } from './parts';

type Row = Run & { created_at: string; model_version_id: string; point_profile: string; manifest_sha256: string | null; replay_of?: string | null };
type Manifest = { manifest_sha256: string; engine: Record<string, string>; model: { sha256: string; matches_calibrated: boolean }; score?: Score; controller: Record<string, string>; artifacts: Record<string, string>; changes_to_model: string[]; time: Record<string, unknown>; replay_of: string | null };
const ENDED = ['stopped', 'failed', 'lost'];
type Compared = { identical: boolean; steps_compared: number; different_inputs: string[]; largest: { point: string; max_difference: number } | null };

type Control = { points: { name: string; unit: string | null; low: number | null; high: number | null; requested: number | null; applied: number | null; sensed: number | null; available: boolean; owner: string }[]; note: string };
const num = (v: number | null) => (v === null ? '–' : String(Number(v.toFixed(3))));

/** What a run depended on, and whether it can be repeated exactly. */
export function RunHistory({ server }: { server: TwinServer }) {
  const { doc: runs, error, reload } = useDoc<Row[]>(server, '/api/runs');
  const [open, setOpen] = useState('');
  const { doc: manifest, error: noManifest, status: manifestStatus, reload: readManifest } = useDoc<Manifest>(server, open ? `/api/runs/${open}/manifest` : null);
  const { doc: control } = useDoc<Control>(server, open ? `/api/runs/${open}/control` : null);
  const [replay, setReplay] = useState<{ of: string; id: string } | null>(null);
  const [result, setResult] = useState<Compared | null>(null);
  const [lost, setLost] = useState('');
  const { busy, failure, run } = useJob();
  useEffect(() => {
    if (!replay || result || lost) return;
    const id = setInterval(() => void (async () => {
      const r = await server.run(replay.id).catch(() => null);
      if (!r || !ENDED.includes(r.status)) return;
      if (r.status !== 'stopped') setLost(`The repetition ended as ${r.status}: ${r.error_text ?? 'no reason given'}`);
      else setResult(await server.request<Compared>(`/api/runs/${replay.of}/compare/${replay.id}`));
      reload();
    })().catch((e: Error) => setLost(`The two runs could not be compared: ${e.message}`)), 700);
    return () => clearInterval(id);
  }, [replay, result, lost, server, reload]);
  const moving = (runs ?? []).some((r) => !ENDED.includes(r.status));
  useEffect(() => {
    if (!moving) return;
    const id = setInterval(reload, 2000);
    return () => clearInterval(id);
  }, [moving, reload]);
  if (error) return <Problem failure={new Error(error)} onRetry={reload} />;
  if (!runs) return <p role="status">Loading runs…</p>;
  const chosen = runs.find((r) => r.run_id === open);
  const blocked = !chosen ? 'Choose a run' : !ENDED.includes(chosen.status) ? 'Stop the run first. Then it can be repeated.' : !chosen.step_index ? 'This run ended before its first whole step, so there is nothing to repeat.' : '';
  return (
    <div className="wb" data-testid="runs">
      <section className="models-card">
        <h2>Runs</h2>
        {!runs.length ? <p className="wb-muted">No run yet. Start one under Digital twin.</p> : (
          <div className="wb-scroll"><table><thead><tr><th>Run</th><th>Started</th><th>State</th><th>Steps</th><th>Clock</th><th>Model</th><th>Repeats</th></tr></thead>
            <tbody>{runs.slice(0, 50).map((r) => <tr key={r.run_id} className={r.run_id === open ? 'on' : ''}><th><button type="button" className="wb-link" onClick={() => { setOpen(r.run_id); setReplay(null); setResult(null); setLost(''); }}>{r.run_id.slice(0, 8)}</button></th><td>{when(r.created_at)}</td><td>{r.status}</td><td>{r.step_index}</td><td>{r.clock_mode}</td><td><code>{short(r.model_version_id)}</code></td><td>{r.replay_of ? r.replay_of.slice(0, 8) : '–'}</td></tr>)}</tbody></table></div>
        )}
      </section>
      {open && (
        <section className="models-card" data-testid="run-detail">
          <h2>Run {open.slice(0, 8)}</h2>
          {noManifest && manifestStatus === 404 ? <p className="wb-warn">This run can be read and not repeated exactly: {noManifest}.</p> : noManifest ? <Problem failure={new Error(noManifest)} onRetry={readManifest} /> : manifest && (
            <>
              <dl className="wb-pairs">
                <div><dt>EnergyPlus</dt><dd>{manifest.engine.version} build {manifest.engine.build}</dd></div>
                <div><dt>score at the start</dt><dd><ScoreBadge score={manifest.score} /></dd></div>
                <div><dt>controller</dt><dd>{manifest.controller.id}</dd></div>
                <div><dt>starts</dt><dd>{show(manifest.time.start_at)}</dd></div>
                <div><dt>manifest</dt><dd><code>{short(manifest.manifest_sha256)}</code></dd></div>
                {Object.entries(manifest.artifacts).map(([k, v]) => <div key={k}><dt>{k}</dt><dd><code>{short(v)}</code></dd></div>)}
              </dl>
              <details><summary>What the live copy changes in the model</summary><ul>{manifest.changes_to_model.map((c) => <li key={c}>{c}</li>)}</ul></details>
              {control && control.points.length > 0 && (
                <details data-testid="control"><summary>Points a client can write: asked for, applied and measured</summary>
                  <p className="wb-muted">{control.note}</p>
                  <div className="wb-scroll"><table><thead><tr><th>Point</th><th>Range</th><th>Asked for</th><th>Applied</th><th>Measured</th><th>Decided by</th></tr></thead>
                    <tbody>{control.points.map((p) => <tr key={p.name}><th><code>{p.name}</code></th><td>{num(p.low)} to {num(p.high)} {p.unit}</td><td>{num(p.requested)}</td><td>{num(p.applied)}</td><td>{num(p.sensed)}</td><td>{p.available ? p.owner : 'not in this model'}</td></tr>)}</tbody></table></div>
                </details>
              )}
              <button type="button" data-testid="reproduce" disabled={!!busy || !!blocked || (!!replay && !result && !lost)} onClick={() => void run('replay', async () => { setResult(null); setLost(''); setReplay({ of: open, id: (await server.request<Run>(`/api/runs/${open}/reproduce`, { body: {}, timeoutMs: 60000 })).run_id }); })}>{replay && !result && !lost ? 'Repeating…' : 'Repeat this run and compare'}</button>
              {blocked && <p className="wb-muted">{blocked}</p>}
            </>
          )}
          <Problem failure={failure} />
          {lost && <p className="wb-bad" role="alert">{lost}</p>}
          {result && <p className={result.identical ? 'wb-ok' : 'wb-warn'} data-testid="reproduce-result">{result.identical ? `✓ Identical in all ${result.steps_compared} samples.` : `${result.steps_compared} samples compared. Largest difference: ${show(result.largest?.max_difference)} at ${result.largest?.point}.`}</p>}
        </section>
      )}
    </div>
  );
}
