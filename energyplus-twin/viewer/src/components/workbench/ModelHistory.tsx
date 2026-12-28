import { useState } from 'react';
import { short } from '../../lib/physics';
import type { TwinServer } from '../../lib/twinServer';
import { Problem, useDoc, useJob, when } from './parts';

type History = {
  active_version_id: string; active_token: string; versions: { id: string; sha256: string; created_at: string; note: string; source: string }[];
  publications: { revision: number; version_id: string; published_at: string; action: string; note: string }[];
};

/** Every publication, newest first, and the way back. */
export function ModelHistory({ server }: { server: TwinServer }) {
  const { doc, error, reload } = useDoc<History>(server, '/api/model/history');
  const [sure, setSure] = useState('');
  const [diff, setDiff] = useState<{ id: string; lines: string[] } | null>(null);
  const { busy, failure, run } = useJob();
  if (error) return <Problem failure={new Error(error)} onRetry={reload} />;
  if (!doc) return <p role="status">Loading the history…</p>;
  const rows = [...doc.publications].reverse();
  return (
    <div className="wb" data-testid="history">
      <section className="models-card">
        <h2>Published models</h2>
        <p className="wb-muted">Reverting checks the earlier model again, publishes it as a new revision and stops live runs. Nothing is removed from this list.</p>
        <Problem failure={failure} onRetry={failure ? () => { setSure(''); reload(); } : undefined} retry="Reload the list" />
        <div className="wb-scroll"><table><thead><tr><th>Revision</th><th>When</th><th>Action</th><th>Note</th><th>Text</th><th>Do</th></tr></thead>
          <tbody>{rows.map((p, i) => {
            const active = i === 0;
            const same = p.version_id === doc.active_version_id;
            return (
              <tr key={p.revision}><th>{p.revision}{active && <span className="heat-badge">active</span>}</th><td>{when(p.published_at)}</td><td>{p.action}</td><td>{p.note}</td><td><code>{short(p.version_id)}</code></td>
                <td className="wb-actions">{!same && <>
                  <button type="button" disabled={!!busy} onClick={() => void run('diff', async () => setDiff({ id: p.version_id, lines: (await server.request<{ diff: string[] }>(`/api/model/compare?a=${p.version_id}&b=active`)).diff }))}>Difference</button>
                  {sure === `${p.revision}` ? <button type="button" className="wb-danger" disabled={!!busy} data-testid="revert-confirm" onClick={() => void run('revert', async () => { await server.request('/api/model/revert', { body: { version_id: p.version_id }, version: doc.active_token, timeoutMs: 180000 }); setSure(''); setDiff(null); reload(); })}>{busy === 'revert' ? 'Checking…' : 'Yes, go back'}</button>
                    : <button type="button" disabled={!!busy} data-testid={`revert-${p.revision}`} onClick={() => setSure(`${p.revision}`)}>Go back to this</button>}
                </>}
                  <button type="button" disabled={!!busy} onClick={() => void run('export', async () => save(`${p.version_id}.json`, await server.request(`/api/model/export?version=${p.version_id}`)))}>Export</button></td></tr>
            );
          })}</tbody></table></div>
        {diff && <><h3>From {short(diff.id)} to the active model</h3>{diff.lines.length ? <pre className="wb-diff" tabIndex={0}>{diff.lines.map((l, i) => <span key={i} className={l.startsWith('+') ? 'add' : l.startsWith('-') ? 'del' : ''}>{l + '\n'}</span>)}</pre> : <p>No difference.</p>}</>}
      </section>
    </div>
  );
}

/** A fetched document as a file, so that a server with tokens works as well. */
function save(name: string, doc: unknown) {
  const url = URL.createObjectURL(new Blob([JSON.stringify(doc, null, 1)], { type: 'application/json' }));
  Object.assign(document.createElement('a'), { href: url, download: name }).click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
