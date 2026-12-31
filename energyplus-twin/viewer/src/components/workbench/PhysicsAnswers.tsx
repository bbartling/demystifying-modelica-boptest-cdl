import { useState } from 'react';
import { ANSWERS, type Advice, type Affected, type Proof, SENSOR_FIELDS, type SensorAnswer, selectionText, sensorPath, show, verdict } from '../../lib/physics';
import type { TwinServer } from '../../lib/twinServer';
import { Problem, useDoc, useJob } from './parts';

const lines = (proof: Proof[]) => [...new Set(proof.filter((p) => p.line).map((p) => `${p.object} line ${p.line}`))].join(', ') || 'no line: a default of EnergyPlus';

/** Six questions with place and evidence, what one zone uses, and which simulated value stands for a sensor. */
export function PhysicsAnswers({ server }: { server: TwinServer }) {
  const { doc, error, reload } = useDoc<Advice>(server, ANSWERS);
  if (error) return <Problem failure={new Error(`Could not load the answers (${error}).`)} onRetry={reload} />;
  if (!doc) return <p role="status">Reading the model…</p>;
  return (
    <div data-testid="answers">
      <p className="wb-muted">{doc.engine_evidence ? 'EnergyPlus reported these methods in a check of exactly this model.' : 'Predicted from the text. After a check of this model, EnergyPlus itself confirms the methods.'}</p>
      {doc.questions.map((q) => (
        <details key={q.id} className="wb-answer" data-testid={`answer-${q.id}`}>
          <summary><span className={`wb-verdict ${verdict(q).tone}`}>{verdict(q).text}</span>{q.question}</summary>
          <p>{q.answer}</p>
          {q.refusal && <p className="wb-warn">{q.refusal}</p>}
          {q.affected.length > 0 && <Where rows={q.affected} />}
          <dl>
            {([['Limits', q.limits], ['It could also be', q.alternatives], ['Measure', q.measurements]] as const).map(([t, v]) => v.length > 0 && <div key={t}><dt>{t}</dt><dd>{v.map((x) => <span key={x} className="wb-line">{x}</span>)}</dd></div>)}
            {([['Uncertainty', q.uncertainty], ['Cost', q.cost], ['Source', q.source]] as const).map(([t, v]) => v && <div key={t}><dt>{t}</dt><dd>{v}</dd></div>)}
          </dl>
        </details>
      ))}
      <Zone doc={doc} server={server} />
    </div>
  );
}

function Where({ rows }: { rows: Affected[] }) {
  return (
    <div className="wb-scroll" tabIndex={0}><table>
      <thead><tr><th>Zone</th><th>Surface</th><th>Construction, layer</th><th>Used</th><th>Evidence</th></tr></thead>
      <tbody>{rows.map((a, i) => <tr key={i}><th>{a.zone}</th><td>{show(a.surface)}</td><td>{show([a.construction, a.layer].filter(Boolean).join(', '))}</td><td>{show(a.method ?? a.room_air ?? 'nothing works yet')}<small>{a.from}</small></td><td>{lines(a.proof)}</td></tr>)}</tbody>
    </table></div>
  );
}

function Zone({ doc, server }: { doc: Advice; server: TwinServer }) {
  const [name, setName] = useState(doc.zones[0]?.zone ?? '');
  const [told, setTold] = useState<Record<string, string>>({ location: 'wall' });
  const [answer, setAnswer] = useState<SensorAnswer | null>(null);
  const { busy, failure, run } = useJob();
  const z = doc.zones.find((x) => x.zone === name);
  if (!z) return <p>This model has no zones.</p>;
  const set = (key: string, value: string) => { setTold((t) => ({ ...t, [key]: value })); setAnswer(null); };
  return (
    <section aria-label="One zone">
      <div className="wb-values"><label>Zone<select data-testid="answer-zone" value={name} onChange={(e) => { setName(e.target.value); setAnswer(null); }}>{doc.zones.map((x) => <option key={x.zone}>{x.zone}</option>)}</select></label>
        <div><small>Room air</small><b>{z.room_air.effective ?? 'nothing works yet'}</b></div><div><small>Zone air</small><b>{z.zone_air.effective}</b></div><div><small>Outdoor and other air</small><b>{z.airflow.effective}</b></div></div>
      {z.room_air.missing.map((m) => <p key={m} className="wb-warn">{m}</p>)}
      <div className="wb-scroll" tabIndex={0}><table>
        <thead><tr><th>Surface</th><th>Construction</th><th>Storage, kJ/(m² K)</th><th>Conduction</th><th>Inside air</th><th>Outside air</th></tr></thead>
        <tbody>{z.surfaces.map((s) => <tr key={s.name}><th>{s.name}</th><td>{show(s.construction)}</td><td>{show(s.storage_kj_m2k)}</td>{[s.conduction, s.inside_convection, s.outside_convection].map((c, i) => <td key={i}>{show(c.effective)}<small>{c.from}{c.basis === 'engine' ? ', confirmed' : ''}</small></td>)}</tr>)}</tbody>
      </table></div>
      <h4>Compare a sensor of this zone</h4>
      <div className="wb-values">
        <label>Place<select data-testid="sensor-place" value={told.location} onChange={(e) => { setTold({ location: e.target.value }); setAnswer(null); }}>{Object.keys(SENSOR_FIELDS).map((k) => <option key={k}>{k}</option>)}</select></label>
        {SENSOR_FIELDS[told.location].map(([key, label, number]) => <label key={key}>{label}<input data-testid={`sensor-${key}`} inputMode={number ? 'decimal' : undefined} value={told[key] ?? ''} onChange={(e) => set(key, e.target.value)} /></label>)}
        <button type="button" data-testid="sensor-ask" disabled={!!busy} onClick={() => void run('sensor', async () => setAnswer(await server.request<SensorAnswer>(sensorPath(name, told))))}>Which simulated value?</button>
      </div>
      <Problem failure={failure} />
      {answer && (
        <div data-testid="sensor-answer" role="status">
          <p><b>{answer.variable ?? (answer.selection?.kind === 'by_transition_height' ? 'It depends on the time step' : 'Unknown')}</b>{answer.key ? ` of ${answer.key}` : ''}. Comparable: <b>{answer.comparable}</b>. {answer.why}</p>
          {selectionText(answer.selection).length > 0 && <ul data-testid="sensor-selection">{selectionText(answer.selection).map((line) => <li key={line}>{line}</li>)}</ul>}
          {answer.missing.length > 0 && <p className="wb-warn">Still needed: {answer.missing.map((m) => answer.sensor_facts[m] ?? m).join('; ')}.</p>}
          <p className="wb-muted">Expect differences from: {answer.errors_to_expect.join('; ')}.</p>
        </div>
      )}
    </section>
  );
}
