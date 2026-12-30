import { useState } from 'react';
import { short } from '../../lib/physics';
import type { TwinServer } from '../../lib/twinServer';
import { Problem, useDoc, useJob, when } from './parts';

type Option = { id: string; name: string; same_nodes: number; same_neighbours: number };
type Changes = { kept: number; gone: { id: string; name: string; kind: string; state: string; ask: string; options: Option[]; more_options: number }[]; new: string[]; moved: { id: string; name: string; why: string }[]; points_gone: string[]; note: string };
type History = {
  active_version_id: string; active_token: string; versions: { id: string; sha256: string; created_at: string; note: string; source: string }[];
  publications: { revision: number; version_id: string; published_at: string; action: string; note: string }[];
};

/** Every publication, newest first, and the way back. */
export function ModelHistory({ server }: { server: TwinServer }) {
  const { doc, error, reload } = useDoc<History>(server, '/api/model/history');
  const [sure, setSure] = useState('');
  const [diff, setDiff] = useState<{ id: string; lines: string[] } | null>(null);
  const [ids, setIds] = useState<{ id: string; doc: Changes } | null>(null);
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
                  <button type="button" disabled={!!busy} data-testid={`ids-${p.revision}`} onClick={() => void run('ids', async () => setIds({ id: p.version_id, doc: await server.request<Changes>(`/api/model/graph/changes?before=${p.version_id}&after=active`) }))}>Names and points</button>
                  {sure === `${p.revision}` ? <button type="button" className="wb-danger" disabled={!!busy} data-testid="revert-confirm" onClick={() => void run('revert', async () => { await server.request('/api/model/revert', { body: { version_id: p.version_id }, version: doc.active_token, timeoutMs: 180000 }); setSure(''); setDiff(null); reload(); })}>{busy === 'revert' ? 'Checking…' : 'Yes, go back'}</button>
                    : <button type="button" disabled={!!busy} data-testid={`revert-${p.revision}`} onClick={() => setSure(`${p.revision}`)}>Go back to this</button>}
                </>}
                  <button type="button" disabled={!!busy} onClick={() => void run('export', async () => save(`${p.version_id}.json`, await server.request(`/api/model/export?version=${p.version_id}`)))}>Export</button></td></tr>
            );
          })}</tbody></table></div>
        {diff && <><h3>From {short(diff.id)} to the active model</h3>{diff.lines.length ? <pre className="wb-diff" tabIndex={0}>{diff.lines.map((l, i) => <span key={i} className={l.startsWith('+') ? 'add' : l.startsWith('-') ? 'del' : ''}>{l + '\n'}</span>)}</pre> : <p>No difference.</p>}</>}
        {ids && (
          <div data-testid="id-changes"><h3>Names and points, from {short(ids.id)} to the active model</h3>
            <p>{ids.doc.kept} parts kept their id, {ids.doc.gone.length} are gone, {ids.doc.new.length} are new. {ids.doc.points_gone.length} points are gone.</p>
            {ids.doc.gone.length > 0 && <ul className="wb-plain">{ids.doc.gone.slice(0, 100).map((g) => <li key={g.id}><b>{g.ask}</b> <small>{g.kind}</small>{g.options.length > 0 && <ul>{g.options.map((o) => <li key={o.id}>{o.name}: {[o.same_nodes && `${o.same_nodes} same nodes`, o.same_neighbours && `${o.same_neighbours} same neighbours`].filter(Boolean).join(', ')}. <code>{o.id}</code></li>)}{g.more_options > 0 && <li>{g.more_options} more</li>}</ul>}</li>)}{ids.doc.gone.length > 100 && <li>{ids.doc.gone.length - 100} more</li>}</ul>}
            {ids.doc.moved.length > 0 && <ul className="wb-plain">{ids.doc.moved.slice(0, 100).map((m) => <li key={m.id}><b>{m.name}</b> has the same name, but {m.why}.</li>)}{ids.doc.moved.length > 100 && <li>{ids.doc.moved.length - 100} more</li>}</ul>}
            {ids.doc.points_gone.length > 0 && <details><summary>Points that are gone</summary><ul className="wb-plain">{ids.doc.points_gone.map((n) => <li key={n}><code>{n}</code></li>)}</ul></details>}
            <p className="wb-muted">{ids.doc.note}</p></div>
        )}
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
