import { useState } from 'react';
import { short, type Finding } from '../../lib/physics';
import type { TwinServer } from '../../lib/twinServer';
import { Findings, Problem, useJob } from './parts';

type Report = { ok: boolean; readiness: string; errors: number; warnings: number; findings: Finding[]; simulation: { name: string; start_at: string; minutes: number; ok: boolean; error: string | null; values: Record<string, number | null> }[] };
export type Candidate = { id: string; sha256: string; note: string; created_at: string };

/** Check, publish or discard one candidate. Publishing needs a second click, because it stops live runs of the old model. */
export function PublishSteps({ server, candidate, onDone }: { server: TwinServer; candidate: Candidate; onDone: (what: 'published' | 'discarded') => void }) {
  const [report, setReport] = useState<Report | null>(null);
  const [sure, setSure] = useState(false);
  const { busy, failure, run } = useJob();
  const path = `/api/model/candidates/${candidate.id}`;
  return (
    <div className="wb-candidate" data-testid="candidate">
      <p><b>Candidate {short(candidate.sha256)}</b> <span className="wb-muted">{candidate.note}</span></p>
      <div className="wb-actions">
        <button type="button" data-testid="candidate-check" disabled={!!busy} onClick={() => void run('check', async () => setReport(await server.request<Report>(`${path}/check`, { body: {}, timeoutMs: 180000 })))}>
          {busy === 'check' ? 'Simulating…' : 'Check with a short simulation'}
        </button>
        {!sure ? (
          <button type="button" data-testid="candidate-publish" disabled={!!busy || !report?.ok} title={report ? '' : 'Check it first'} onClick={() => setSure(true)}>Publish…</button>
        ) : (
          <button type="button" className="wb-danger" data-testid="candidate-confirm" disabled={!!busy} onClick={() => void run('publish', async () => { await server.request(`${path}/publish`, { body: {}, timeoutMs: 180000 }); onDone('published'); })}>
            {busy === 'publish' ? 'Publishing…' : 'Yes, make it the active model and stop live runs'}
          </button>
        )}
        <button type="button" data-testid="candidate-discard" disabled={!!busy} onClick={() => void run('discard', async () => { await server.request(path, { method: 'DELETE' }); onDone('discarded'); })}>Discard</button>
      </div>
      <Problem failure={failure} />
      {report && (
        <>
          <p className={report.ok ? 'wb-ok' : 'wb-bad'} data-testid="candidate-result">{report.ok ? '✓ It simulates.' : '✕ It can not be published.'} {report.errors} errors, {report.warnings} warnings.</p>
          <Findings items={report.findings} />
          <ul className="wb-plain">
            {report.simulation.map((s) => <li key={s.name}>{s.ok ? '✓' : '✕'} {s.name}, {s.start_at.replace('T', ' ')}, {s.minutes} min{s.error ? `: ${s.error}` : ''}</li>)}
          </ul>
        </>
      )}
    </div>
  );
}
