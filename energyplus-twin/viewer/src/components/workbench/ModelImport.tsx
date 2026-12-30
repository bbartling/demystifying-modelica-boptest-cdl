import { lazy, Suspense, useState } from 'react';
import { type Finding, show, short } from '../../lib/physics';
import type { TwinServer } from '../../lib/twinServer';
import { Findings, Problem, useDoc, useJob, when } from './parts';
import { Conversion } from './Conversion';
import { type Candidate, PublishSteps } from './PublishSteps';

const ModelGeometry = lazy(() => import('../geometry/ModelGeometry').then((m) => ({ default: m.ModelGeometry })));

type Receipt = { id: string; checked_at: string; bills: { fuel: string }; result: { pass: boolean; nmbe_pct: number; cvrmse_pct: number }; weather: { name: string; source: string; identity: string } };
type Doc = {
  id: string; created_at: string; kind: 'calibrated' | 'fresh'; title: string; source: string; model_file: string; weather_file: string | null; format: string; changes: string[]; sha256: string | null; readiness: string;
  conversion?: { file?: string; errors?: number } | null; errors: number; warnings: number; findings?: Finding[]; summary: Record<string, unknown> | null; weather: Record<string, unknown> | null; candidate_id: string | null;
  calibration: { status: string; declared: Record<string, unknown> | null; verified: Record<string, unknown> | null; note: string; receipts?: Receipt[] };
};

async function fileBody(file: File) {
  const bytes = new Uint8Array(await file.arrayBuffer());
  try {
    return { name: file.name, text: new TextDecoder('utf-8', { fatal: true, ignoreBOM: true }).decode(bytes) };
  } catch {
    let raw = '';
    for (let i = 0; i < bytes.length; i += 0x8000) raw += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
    return { name: file.name, base64: btoa(raw) };
  }
}

/** Bring in a model of your own. It is kept and examined, and becomes active only in a later step. */
export function ModelImport({ server }: { server: TwinServer }) {
  const { doc: list, error, reload } = useDoc<{ imports: Doc[] }>(server, '/api/model/imports');
  const { doc: waiting, error: waitingError, reload: reloadCandidates } = useDoc<{ candidates: Candidate[] }>(server, '/api/model/candidates');
  const [kind, setKind] = useState<'fresh' | 'calibrated'>('fresh');
  const [files, setFiles] = useState<{ model?: File; weather?: File; evidence: File[] }>({ evidence: [] });
  const [title, setTitle] = useState('');
  const [source, setSource] = useState('');
  const [claim, setClaim] = useState({ nmbe_pct: '', cvrmse_pct: '' });
  const [doc, setDoc] = useState<Doc | null>(null);
  const [zone, setZone] = useState<string | null>(null);
  const [notice, setNotice] = useState('');
  const [staged, setStaged] = useState(''); // until the list has been read again
  const { busy, failure, run } = useJob();
  const again = () => { reload(); reloadCandidates(); };
  const send = () => run('import', async () => {
    const numbers = Object.fromEntries(Object.entries(claim).filter(([, v]) => v.trim()).map(([k, v]) => [k, Number(v.replace(',', '.'))]));
    if (Object.values(numbers).some((v) => !Number.isFinite(v))) throw new Error('NMBE and CV(RMSE) must be numbers.');
    const body = {
      kind, title, source, model: await fileBody(files.model!), weather: files.weather ? await fileBody(files.weather) : null,
      evidence: await Promise.all(files.evidence.map(fileBody)), calibration: kind === 'calibrated' && Object.keys(numbers).length ? numbers : null,
    };
    setDoc(await server.request<Doc>('/api/model/imports', { body, timeoutMs: 120000 }));
    setNotice('');
    again();
  });
  return (
    <div className="wb" data-testid="import">
      <section className="models-card">
        <h2>Bring in a model</h2>
        <form className="wb-form" onSubmit={(e) => { e.preventDefault(); void send(); }}>
          <fieldset>
            <legend>What is it?</legend>
            <label className="wb-choice"><input type="radio" name="kind" checked={kind === 'fresh'} onChange={() => setKind('fresh')} /><span><b>New model</b> Nobody has compared it with a real building.</span></label>
            <label className="wb-choice"><input type="radio" name="kind" checked={kind === 'calibrated'} onChange={() => setKind('calibrated')} /><span><b>Calibrated model</b> It was fitted to measured data elsewhere. Its settings stay as they are.</span></label>
          </fieldset>
          <label>Model file (IDF or epJSON)<input type="file" required accept=".idf,.epjson,.json" data-testid="import-model" onChange={(e) => setFiles({ ...files, model: e.target.files?.[0] })} /></label>
          <label>Weather file (EPW), if it has its own<input type="file" accept=".epw" data-testid="import-weather" onChange={(e) => setFiles({ ...files, weather: e.target.files?.[0] })} /></label>
          <label>Bills, meter data or reports<input type="file" multiple onChange={(e) => setFiles({ ...files, evidence: [...(e.target.files ?? [])] })} /></label>
          <label>Name<input value={title} maxLength={200} onChange={(e) => setTitle(e.target.value)} /></label>
          <label>Where it comes from<input value={source} maxLength={500} onChange={(e) => setSource(e.target.value)} /></label>
          {kind === 'calibrated' && (
            <>
              <label>NMBE the supplier states (%)<input inputMode="decimal" value={claim.nmbe_pct} onChange={(e) => setClaim({ ...claim, nmbe_pct: e.target.value })} /></label>
              <label>CV(RMSE) the supplier states (%)<input inputMode="decimal" value={claim.cvrmse_pct} onChange={(e) => setClaim({ ...claim, cvrmse_pct: e.target.value })} /></label>
              <p className="wb-muted">These numbers are stored as a claim. This server confirms them only when it has repeated the year against your bills.</p>
            </>
          )}
          <button type="submit" data-testid="import-send" disabled={!!busy || !files.model}>{busy === 'import' ? 'Reading the model…' : 'Keep and examine it'}</button>
        </form>
        <Problem failure={failure} />
      </section>

      {doc && (
        <section className="models-card" data-testid="import-result">
          <h2>{doc.title || doc.model_file}</h2>
          <p>{doc.conversion?.file ? 'The text as it came can not be used by this server. Its converted text is below.' : doc.errors ? `✕ ${doc.errors} ${doc.errors === 1 ? 'error' : 'errors'}. ${doc.findings?.some((f) => f.code === 'version') ? 'See the way to the version of this server below.' : 'Correct the file and bring it in again.'}` : '✓ The text can be read. A simulation is the next step.'}</p>
          <Findings items={doc.findings ?? []} />
          <dl className="wb-pairs">
            {Object.entries(doc.summary ?? {}).map(([k, v]) => <div key={k}><dt>{k.replaceAll('_', ' ')}</dt><dd>{show(v)}</dd></div>)}
            <div><dt>weather</dt><dd>{doc.weather_file ?? 'the file of this server'}</dd></div>
            <div><dt>last calibration check</dt><dd>{doc.calibration.status}</dd></div>
          </dl>
          {!!doc.calibration.receipts?.length && <div className="wb-scroll"><table data-testid="import-receipts">
            <caption>Checks of the calibration. Each counts only for the weather and EnergyPlus it used.</caption>
            <thead><tr><th>checked</th><th>fuel</th><th>within limits</th><th>NMBE</th><th>CV(RMSE)</th><th>weather used</th></tr></thead>
            <tbody>{doc.calibration.receipts.map((r) => <tr key={r.id}><th>{when(r.checked_at)}</th><td>{r.bills.fuel.replaceAll('_', ' ')}</td><td>{r.result.pass ? 'yes' : 'no'}</td><td>{r.result.nmbe_pct} %</td><td>{r.result.cvrmse_pct} %</td><td>{r.weather.source === 'import' ? r.weather.name : 'file of this server'} <code>{short(r.weather.identity)}</code></td></tr>)}</tbody></table></div>}
          {doc.changes.length > 0 && <p className="wb-warn">Converted on arrival: {doc.changes.join('; ')}. The original file is kept.</p>}
          {(doc.conversion?.file ? doc.conversion.errors === 0 : doc.errors === 0) && waiting && staged !== doc.id && !waiting.candidates.some((c) => c.id === doc.candidate_id) && <button type="button" data-testid="import-stage" disabled={!!busy} onClick={() => void run('stage', async () => {
            await server.request<Candidate>(`/api/model/imports/${doc.id}/candidate`, { body: {}, timeoutMs: 60000 });
            setStaged(doc.id);
            setDoc(await server.request<Doc>(`/api/model/imports/${doc.id}`));
            again();
          })}>{doc.conversion?.file ? 'Make the converted text a candidate' : 'Make it a candidate'}</button>}
        </section>
      )}

      {doc && <Conversion key={doc.id} server={server} importId={doc.id} onDone={() => void server.request<Doc>(`/api/model/imports/${doc.id}`).then(setDoc)} />}

      {doc?.sha256 && (
        <section className="models-card" data-testid="import-shape">
          <h2>Its shape</h2>
          <p className="wb-muted">What the surfaces of this text describe, and whether each zone closes. No simulation is needed for this.</p>
          <Suspense fallback={<p>Loading the drawing…</p>}><ModelGeometry key={`${doc.id} ${doc.conversion?.file ?? ''}`} server={server} version={`import:${doc.id}`} selected={zone} onSelect={setZone} /></Suspense>
        </section>
      )}

      <section className="models-card">
        <h2>Candidates</h2>
        {notice && <p className="wb-ok" role="status">{notice}</p>}
        {waitingError && <Problem failure={new Error(waitingError)} onRetry={again} />}
        {waiting && !waiting.candidates.length && <p className="wb-muted">None. A candidate waits here until you check and publish it.</p>}
        {waiting?.candidates.map((c) => <PublishSteps key={c.id} server={server} candidate={c} onDone={(what) => { setStaged(''); setNotice(what === 'published' ? 'Published. It is the active model now.' : 'Discarded.'); again(); }} />)}
      </section>

      <section className="models-card">
        <h2>Models brought in</h2>
        {error && <p className="wb-bad">{error}</p>}
        {!list?.imports.length ? <p className="wb-muted">None yet.</p> : (
          <div className="wb-scroll"><table><thead><tr><th>Name</th><th>When</th><th>Kind</th><th>State</th><th>Calibration</th><th>Text</th></tr></thead>
            <tbody>{list.imports.map((d) => <tr key={d.id}><th><button type="button" className="wb-link" onClick={() => void run('open', async () => setDoc(await server.request<Doc>(`/api/model/imports/${d.id}`)))}>{d.title || d.model_file}</button></th><td>{when(d.created_at)}</td><td>{d.kind}</td><td>{d.readiness.replaceAll('_', ' ')}</td><td>{d.calibration.status}</td><td><code>{short(d.sha256)}</code></td></tr>)}</tbody></table></div>
        )}
      </section>
    </div>
  );
}
