import { ScoreBadge } from '../ScoreBadge';
import { useEffect, useMemo, useState } from 'react';
import { type Change, hasSlider, type PhysicsDoc, type Preview, readNumber, type Setting, show, slot, type Value, withChange } from '../../lib/physics';
import type { TwinServer } from '../../lib/twinServer';
import { Findings, Problem, useDoc, useJob } from './parts';
import { type Candidate, PublishSteps } from './PublishSteps';
import { PhysicsAnswers } from './PhysicsAnswers';
import { Experiments } from './Experiments';

/** Ten sections of settings. Edits collect in a list, and nothing leaves that list without a click. */
export function PhysicsSettings({ server }: { server: TwinServer }) {
  const { doc, error, reload } = useDoc<PhysicsDoc>(server, '/api/model/physics');
  const [advanced, setAdvanced] = useState(false);
  const [open, setOpen] = useState('conduction');
  const [asking, setAsking] = useState(false);
  const [changes, setChanges] = useState<Change[]>([]);
  const [profile, setProfile] = useState('');
  const [preview, setPreview] = useState<Preview | null>(null);
  const [candidate, setCandidate] = useState<Candidate | null>(null);
  const [notice, setNotice] = useState('');
  const { busy, failure, run } = useJob();
  const key = JSON.stringify([changes, profile]);
  useEffect(() => setPreview(null), [key, doc?.model_sha256]);
  const names = useMemo(() => Object.fromEntries((doc?.sections ?? []).flatMap((s) => s.settings.map((x) => [x.id, x.name]))), [doc]);

  if (error) return <Problem failure={new Error(`Could not load model settings (${error}).`)} onRetry={reload} />;
  if (!doc) return <p role="status">Loading model settings…</p>;
  const section = doc.sections.find((s) => s.id === open) ?? doc.sections[0];
  const shown = section.settings.filter((s) => advanced || s.level === 'basic');
  const picked = doc.profiles.find((p) => p.id === profile);
  const body = { changes, profile: profile || null };
  const pending = changes.length + (picked?.changes.length ?? 0);
  const clear = () => { setChanges([]); setProfile(''); };

  return (
    <div className="wb" data-testid="physics">
      <div className="heat-meta">
        <span>EnergyPlus {doc.engine_version}</span>
        <span>Live zone timestep <b>{doc.live_step_seconds} s</b></span>
        <ScoreBadge score={doc.score} />
      </div>
      <p className="heat-sha">Active model SHA-256 <code>{doc.model_sha256}</code></p>
      <Findings items={doc.findings} empty="No physics settings of this model contradict each other." />

      <div className="wb-split">
        <nav className="wb-nav" aria-label="Physics sections">
          {doc.sections.map((s, i) => (
            <button key={s.id} type="button" aria-current={s.id === section.id} data-testid={`section-${s.id}`} onClick={() => setOpen(s.id)}>
              <span>{i + 1}</span>{s.title}{s.findings.length > 0 && <em title="has findings">!</em>}
            </button>
          ))}
        </nav>
        <section aria-label={section.title}>
          <div className="wb-head">
            <div><h3>{section.title}</h3><p>{section.summary}</p></div>
            {section.settings.length > 0 && <label className="wb-switch"><input type="checkbox" data-testid="advanced" checked={advanced} onChange={(e) => setAdvanced(e.target.checked)} /> Advanced settings</label>}
          </div>
          <Findings items={section.findings} />
          {shown.map((s) => <SettingCard key={s.id} s={s} changes={changes} onChange={(c, now) => setChanges((list) => withChange(list, c, now))} />)}
          {section.settings.length > shown.length && <button type="button" className="wb-more" onClick={() => setAdvanced(true)}>Show {section.settings.length - shown.length} advanced settings</button>}
          {section.id === 'weather' && <WeatherTable doc={doc} />}
          {section.id === 'solver' && <Clocks doc={doc} />}
          {section.id === 'experiments' && <Experiments server={server} doc={doc} body={body} pending={pending} />}
        </section>
      </div>

      <details className="wb-box">
        <summary>Profiles: starting points for a kind of building</summary>
        <p className="wb-muted">A profile only fills the change list below. Your model keeps its settings until you publish a checked candidate.</p>
        <div className="wb-profiles">
          {doc.profiles.map((p) => (
            <article key={p.id} className={p.id === profile ? 'on' : ''}>
              <h4>{p.name}</h4><p>{p.use}</p>
              <dl><dt>Sets</dt><dd>{Object.entries(p.settings).map(([k, v]) => `${names[k] ?? k}: ${v}`).join('; ') || 'nothing'}</dd><dt>Needs</dt><dd><Lines of={p.inputs} /></dd><dt>Assumes</dt><dd><Lines of={p.assumes} /></dd><dt>Not for</dt><dd><Lines of={p.avoid} /></dd><dt>Cost</dt><dd>{p.cost}</dd><dt>Validate with</dt><dd><Lines of={p.validate} /></dd></dl>
              {!p.usable && <p className="wb-warn">Not possible with this model: {p.missing.join('; ')}.</p>}
              <button type="button" data-testid={`profile-${p.id}`} disabled={!p.usable} onClick={() => setProfile(p.id === profile ? '' : p.id)}>{p.id === profile ? 'Remove from changes' : p.changes.length ? 'Add to changes' : 'Already set this way'}</button>
            </article>
          ))}
        </div>
      </details>

      <details className="wb-box" onToggle={(e) => { if (e.target === e.currentTarget) setAsking(e.currentTarget.open); }}>
        <summary data-testid="answers-open">Questions about this building, its zones and sensors</summary>
        {asking && <PhysicsAnswers key={doc.model_sha256} server={server} />}
      </details>

      <details className="wb-box">
        <summary>What this model says about itself</summary>
        <dl className="wb-facts">{doc.facts.map((f) => <div key={f.id}><dt>{f.question}</dt><dd>{show(f.answer)}<small>Evidence: {f.evidence}</small></dd></div>)}</dl>
      </details>

      <section className="wb-changes" data-testid="changes" aria-label="Changes">
        <h3>Changes to try</h3>
        {notice && <p className="wb-ok" role="status">{notice}</p>}
        {!pending && !candidate && <p className="wb-muted">Change a setting above. The active model stays as it is.</p>}
        {picked && <p>Profile <b>{picked.name}</b>: {picked.changes.map((c) => `${names[c.id] ?? c.id} ${show(c.from)} → ${show(c.to)}`).join('; ') || 'already set'}</p>}
        {changes.length > 0 && (
          <ul className="wb-plain">
            {changes.map((c) => (
              <li key={slot(c.id, c.name)}>{names[c.id]}{c.name ? ` of ${c.name}` : ''} → <b>{c.value}</b> <button type="button" aria-label={`Remove ${names[c.id]}`} onClick={() => setChanges((l) => l.filter((x) => x !== c))}>×</button></li>
            ))}
          </ul>
        )}
        {pending > 0 && (
          <div className="wb-actions">
            <button type="button" data-testid="preview" disabled={!!busy} onClick={() => void run('preview', async () => setPreview(await server.request<Preview>('/api/model/physics/preview', { body })))}>Show the difference</button>
            <button type="button" data-testid="stage" disabled={!!busy || !preview?.changed || preview.blocked} title={preview ? '' : 'Look at the difference first'} onClick={() => void run('stage', async () => {
              setCandidate(await server.request<Candidate>('/api/model/physics/stage', { body: { ...body, expected_sha256: preview?.before_sha256 } }));
              setNotice('');
              clear();
            })}>Make a candidate</button>
            <button type="button" onClick={() => { setOpen('experiments'); }}>Compare in an experiment</button>
            <button type="button" onClick={clear}>Clear</button>
          </div>
        )}
        <Problem failure={failure} />
        {preview && (
          <div data-testid="difference">
            {!preview.changed && <p>Nothing would change.</p>}
            {preview.ends_calibration && <p className="wb-warn">The calibration score belongs to the present text. The changed model has no score until you compare it with measured data.</p>}
            <Findings items={preview.findings} />
            {preview.diff.length > 0 && <pre className="wb-diff" tabIndex={0}>{preview.diff.map((l, i) => <span key={i} className={l.startsWith('+') ? 'add' : l.startsWith('-') ? 'del' : ''}>{l + '\n'}</span>)}</pre>}
          </div>
        )}
        {candidate && (
          <PublishSteps server={server} candidate={candidate} onDone={(what) => {
            setCandidate(null);
            setNotice(what === 'published' ? 'Published. The version before it is under Models & sources, History.' : 'Discarded. The active model did not change.');
            reload();
          }} />
        )}
      </section>
    </div>
  );
}

const Lines = ({ of }: { of: string[] }) => <>{of.map((t) => <span key={t} className="wb-line">{t}</span>)}</>;

function SettingCard({ s, changes, onChange }: { s: Setting; changes: Change[]; onChange: (c: Change, now: Value | undefined) => void }) {
  const [name, setName] = useState(s.instances?.[0]?.name ?? '');
  const item = s.per ? s.instances?.find((i) => i.name === name) : undefined;
  const now = s.per ? item?.value : s.value;
  const from = s.per ? item?.from : s.from;
  const effective = s.per ? item?.effective : s.effective;
  const why = s.per ? item?.why : s.why;
  const mine = changes.find((c) => slot(c.id, c.name) === slot(s.id, s.per ? name : undefined));
  const absent = Boolean(s.per && !s.instances?.length);
  const set = (value: string | number) => onChange({ id: s.id, value, ...(s.per ? { name } : {}) }, now);
  return (
    <article className={'wb-setting' + (mine ? ' changed' : '')} data-testid={`setting-${s.id}`}>
      <div className="wb-head">
        <div><h4>{s.name}</h4><code>{s.object} · {s.idf_field}</code></div>
        <span className={'heat-badge ' + (from === 'default' ? 'heat-default' : '')}>{absent ? 'Not in this model' : from === 'default' ? 'EnergyPlus default' : 'Set in the model'}</span>
      </div>
      <p>{s.explanation}</p>
      {!absent && (
        <div className="wb-values">
          {s.per && s.instances!.length > 1 && <label>Object<select value={name} onChange={(e) => setName(e.target.value)}>{s.instances!.map((i) => <option key={i.name}>{i.name}</option>)}</select></label>}
          <div><small>Now</small><b>{show(now, s.units)}</b></div>
          <div><small>In a live run</small><b>{effective === null ? 'not used' : show(effective, s.units)}</b></div>
          <div><small>Default</small><b>{s.object === 'Zone' ? 'as the building' : show(s.default, s.units)}</b></div>
          {s.editable ? <Input key={name} s={s} value={mine?.value ?? now ?? ''} onSet={set} /> : <div><small>Editing</small><b>in the model text</b></div>}
        </div>
      )}
      {why && <p className="wb-muted">{why[0].toUpperCase() + why.slice(1)}.</p>}
      {s.choice_help && <p className="wb-muted">{s.choice_help[String(mine?.value ?? now ?? '')]}</p>}
      <details>
        <summary>Applies to, limits, cost and source</summary>
        <dl><dt>Applies to</dt><dd>{s.applies}</dd>{s.companions.length > 0 && <><dt>Goes with</dt><dd>{s.companions.join('; ')}</dd></>}<dt>Limits</dt><dd>{s.limitations}</dd><dt>Numerics</dt><dd>{s.numerics}</dd><dt>Computing cost</dt><dd>{s.cost}</dd><dt>Takes effect</dt><dd>{s.restart ? 'with the next run' : 'at once'}</dd><dt>Source</dt><dd>{s.source}</dd></dl>
      </details>
    </article>
  );
}

function Input({ s, value, onSet }: { s: Setting; value: string | number; onSet: (v: string | number) => void }) {
  const [text, setText] = useState(String(value));
  useEffect(() => setText(String(value)), [value]);
  if (s.type === 'choice') {
    return (
      <label>Try<select data-testid={`input-${s.id}`} value={String(value)} onChange={(e) => onSet(s.choices!.find((c) => String(c) === e.target.value)!)}>
        {!s.choices!.some((c) => String(c) === String(value)) && <option value={String(value)}>{String(value) || 'choose'}</option>}
        {s.choices!.map((c) => <option key={c} value={String(c)}>{c}</option>)}
      </select></label>
    );
  }
  const read = readNumber(text, s);
  const commit = (t: string) => { setText(t); const r = readNumber(t, s); if ('value' in r) onSet(r.value); };
  const bad = 'error' in read && text !== '';
  return (
    <label>Try{s.units ? ` (${s.units})` : ''}
      <input data-testid={`input-${s.id}`} inputMode="decimal" value={text} aria-invalid={bad} onChange={(e) => commit(e.target.value)} />
      {hasSlider(s) && <input type="range" aria-label={`${s.name}, slider`} min={s.low!} max={s.high!} step={s.type === 'integer' ? 1 : (s.high! - s.low!) / 100} value={'value' in read ? read.value : s.low!} onChange={(e) => commit(String(Number(Number(e.target.value).toPrecision(4))))} />}
      {bad && <small className="wb-bad">{read.error}</small>}
    </label>
  );
}

function WeatherTable({ doc }: { doc: PhysicsDoc }) {
  return (
    <>
      <h4>Weather inputs</h4>
      <p className="wb-muted">Which ones come from the weather file, and which a client could replace while a run goes on. The list of actuators was read from a running model.</p>
      <div className="wb-scroll"><table><thead><tr><th>Input</th><th>Weather file</th><th>During a run</th><th>Otherwise</th></tr></thead>
        <tbody>{doc.weather_inputs.map((w) => <tr key={w.variable}><th>{w.variable}</th><td>{w.weather_file ?? '–'}</td><td>{w.runtime ? `✓ ${w.actuator?.[1]}` : '✕ no actuator'}</td><td>{w.other ?? '–'}{w.note && <small>{w.note}</small>}</td></tr>)}</tbody></table></div>
    </>
  );
}

function Clocks({ doc }: { doc: PhysicsDoc }) {
  const keys = Object.keys(doc.clocks[0] ?? {}).filter((k) => k !== 'id');
  return (
    <>
      <h4>Six different clocks</h4>
      <div className="wb-scroll"><table><thead><tr>{keys.map((k) => <th key={k}>{k.replaceAll('_', ' ')}</th>)}</tr></thead><tbody>{doc.clocks.map((c, i) => <tr key={i}>{keys.map((k, j) => (j ? <td key={k}>{show(c[k])}</td> : <th key={k}>{show(c[k])}</th>))}</tr>)}</tbody></table></div>
    </>
  );
}
