import { useEffect, useState } from 'react';
import { type Finding, short } from '../../lib/physics';
import type { TwinServer } from '../../lib/twinServer';
import { Findings, Problem, useDoc, useJob } from './parts';

type Step = { from: string; to: string; tool: string; ready?: boolean; tool_sha256?: string; input_sha256?: string; result_sha256?: string; seconds?: number; warnings?: string[]; warning_count?: number };
type Thing = { object: string; name: string };
type Change = Thing & { fields: { field: string; before: string | null; after: string | null }[]; field_count: number };
export type ConversionDoc = {
  plan: { from: string | null; to: string; steps: Step[]; missing: string[]; possible: boolean; why: string | null };
  job: { state: 'running' | 'done' | 'failed' | 'stopped'; step: number; steps: number; at: string | null; error: string | null } | null;
  result: { state: string; file?: string; why?: string; errors?: number; findings?: Finding[]; steps?: Step[]; seconds?: number; note?: string; does_not_fit?: (Thing & { why: string })[];
    diff?: { objects_before: number; objects_after: number; changed: Change[]; added: Thing[]; removed: Thing[]; counts: { changed: number; added: number; removed: number; relabelled: number } } } | null;
};

/** From the version of a model to the version of this server: what would be done, what was done, and what is different. The original stays. */
export function Conversion({ server, importId, onDone }: { server: TwinServer; importId: string; onDone: () => void }) {
  const url = `/api/model/imports/${importId}/conversion`;
  const { doc, error, status, reload } = useDoc<ConversionDoc>(server, url);
  const [live, setLive] = useState<ConversionDoc | null>(null);
  const { busy, failure, run } = useJob();
  const seen = live ?? doc;
  const running = seen?.job?.state === 'running';
  useEffect(() => {
    if (!running) return;
    let off = false;
    const timer = setInterval(() => void server.request<ConversionDoc>(url).then((d) => {
      if (off) return;
      setLive(d);
      if (d.job?.state !== 'running') onDone();
    }).catch(() => undefined), 1000);
    return () => { off = true; clearInterval(timer); };
  }, [running, server, url]); // eslint-disable-line react-hooks/exhaustive-deps
  if (status === 404) return null; // a server before this one: it converts nothing, and says so in its finding
  if (error) return <Problem failure={new Error(error)} onRetry={reload} />;
  if (!seen || (seen.plan.from === seen.plan.to && !seen.result)) return null;
  const { plan, job, result } = seen;
  const diff = result?.diff;
  return (
    <section className="models-card" data-testid="conversion" data-state={result?.file ? 'done' : job?.state ?? 'preview'}>
      <h2>From EnergyPlus {plan.from ?? 'of an unknown version'} to {plan.to}</h2>
      {!result?.file && (
        <>
          {plan.possible ? <p>{plan.steps.length} {plan.steps.length === 1 ? 'step' : 'steps'} with the programs that came with EnergyPlus, in a private folder on the server. Each result is checked before the next step. Your original and the active model stay as they are.</p>
            : <p className="wb-warn" role="alert">It can not be converted here: {plan.why}.</p>}
          {plan.steps.length > 0 && <ol className="wb-steps">{plan.steps.map((s) => <li key={s.from}>{s.from} → {s.to}{s.ready ? '' : ' · its program is not installed'}</li>)}</ol>}
          {running ? <p role="status">Step {job!.step} of {job!.steps || plan.steps.length}{job!.at ? `, ${job!.at}` : ''}… <button type="button" data-testid="conversion-stop" onClick={() => void run('stop', async () => { await server.request(url, { method: 'DELETE' }); })}>Stop</button></p>
            : plan.possible && <button type="button" data-testid="conversion-start" disabled={!!busy} onClick={() => void run('start', async () => { await server.request(url, { body: {} }); setLive(await server.request<ConversionDoc>(url)); })}>{job || result ? 'Convert again' : 'Convert it'}</button>}
          {(job?.state === 'failed' || job?.state === 'stopped' || (!job && result?.why)) && <p className="wb-warn" role="alert">{job?.state === 'stopped' ? 'Stopped. Nothing of it was kept.' : `Not converted. ${job?.error ?? result?.why}`}</p>}
        </>
      )}
      {result?.file && diff && (
        <>
          <p className={result.errors ? 'wb-warn' : 'wb-ok'}>{result.errors ? `✕ Converted, and the result has ${result.errors} errors.` : `✓ Converted in ${result.steps!.length} steps and checked again. It is a proposal until you make it a candidate and publish it.`}</p>
          <Findings items={result.findings ?? []} />
          <p>{diff.objects_before} objects before, {diff.objects_after} after. {diff.counts.changed} changed, {diff.counts.added} added, {diff.counts.removed} removed. In {diff.counts.relabelled} more only the name of a field is new.</p>
          {diff.changed.length > 0 && <details><summary>Changed objects</summary><ul>{diff.changed.map((c) => <li key={`${c.object} ${c.name}`}><b>{c.object}</b> {c.name}<ul>{c.fields.map((f) => <li key={f.field}>{f.field}: {f.before ?? 'not there'} → {f.after ?? 'not there'}</li>)}</ul></li>)}</ul></details>}
          {[...diff.added, ...diff.removed].length > 0 && <details><summary>Added and removed objects</summary><ul>{diff.added.map((c) => <li key={`a ${c.object} ${c.name}`}>added {c.object} {c.name}</li>)}{diff.removed.map((c) => <li key={`r ${c.object} ${c.name}`}>removed {c.object} {c.name}</li>)}</ul></details>}
          <details><summary>Programs, hashes and warnings</summary><div className="wb-scroll"><table>
            <thead><tr><th>step</th><th>program</th><th>input</th><th>result</th><th>time</th><th>warnings</th></tr></thead>
            <tbody>{result.steps!.map((s) => <tr key={s.from}><th>{s.from} → {s.to}</th><td><code>{short(s.tool_sha256 ?? '')}</code></td><td><code>{short(s.input_sha256 ?? '')}</code></td><td><code>{short(s.result_sha256 ?? '')}</code></td><td>{s.seconds} s</td><td>{s.warnings?.length ? <details><summary>{s.warning_count}</summary><ul>{s.warnings.map((w, i) => <li key={i}>{w}</li>)}</ul></details> : 'none'}</td></tr>)}</tbody>
          </table></div></details>
          <p className="wb-muted">{result.note}</p>
        </>
      )}
      <Problem failure={failure} />
    </section>
  );
}
