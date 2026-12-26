import { useEffect, useState } from 'react';
import type { TwinServer } from '../lib/twinServer';
import { MODE_LABEL, RUNS_ON_LABEL, type TwinProjectBundle } from '../lib/projectConfig';
import { CodePanel } from './CodePanel';

type Pane = 'topology' | 'idf' | 'modelica' | 'cdl';

export default function ModelsTab({ server }: { server: TwinServer }) {
  const [pane, setPane] = useState<Pane>('topology');
  const [bundle, setBundle] = useState<TwinProjectBundle | null>(null);
  const [idf, setIdf] = useState('');
  const [mo, setMo] = useState('');
  const [cdl, setCdl] = useState('');
  const [svg, setSvg] = useState('');
  const [error, setError] = useState('');

  useEffect(() => {
    void server.projectConfig().then(setBundle).catch((e) => setError(String((e as Error).message)));
  }, [server]);

  useEffect(() => {
    if (pane !== 'idf' || idf) return;
    void server.sourceText('idf').then(setIdf).catch((e) => setError(String((e as Error).message)));
  }, [pane, idf, server]);
  useEffect(() => {
    if (pane !== 'modelica' || mo) return;
    void server.sourceText('modelica').then(setMo).catch((e) => setError(String((e as Error).message)));
  }, [pane, mo, server]);
  useEffect(() => {
    if (pane !== 'cdl' || cdl) return;
    void Promise.all([server.sourceText('cdl'), server.sourceText('cdl_diagram')])
      .then(([json, diagram]) => {
        setCdl(json);
        setSvg(diagram);
      })
      .catch((e) => setError(String((e as Error).message)));
  }, [pane, cdl, server]);

  if (!bundle) return <main className="models-tab">{error || 'Loading model sources…'}</main>;

  const { config, site_weather_mismatch, validation } = bundle;
  const w = config.weather;
  const b = config.building;

  return (
    <main className="models-tab" data-testid="models-tab">
      <nav className="models-subtabs" role="tablist" aria-label="Model sources">
        {(['topology', 'idf', 'modelica', 'cdl'] as const).map((p) => (
          <button key={p} type="button" role="tab" aria-selected={pane === p} data-testid={`models-${p}`} onClick={() => setPane(p)}>
            {p === 'topology' ? 'Where it runs' : p === 'idf' ? 'IDF' : p === 'modelica' ? 'Modelica' : 'CDL'}
          </button>
        ))}
      </nav>

      {site_weather_mismatch && (
        <div className="models-alert bad" role="alert" data-testid="weather-mismatch">
          {site_weather_mismatch.message} IDF site {String(site_weather_mismatch.idf.latitude)}°, {String(site_weather_mismatch.idf.longitude)}° vs EPW {String(site_weather_mismatch.epw.label)}.
        </div>
      )}
      {config.handoff.mode === 'monitor_readonly' && <HandoffNote />}

      {pane === 'topology' && (
        <section className="models-grid">
          <article className="models-card">
            <h2>Simulation mode</h2>
            <p><strong>{MODE_LABEL[config.simulation_mode]}</strong></p>
            <dl>
              <dt>FMU required</dt><dd>{config.fmu_required ? 'yes' : 'no'}</dd>
              <dt>Modelica in image</dt><dd>{config.modelica_solver_available ? 'yes' : 'no (default)'}</dd>
              <dt>Calibrated IDF</dt><dd>{validation.ok ? 'ready' : 'see issues'}</dd>
            </dl>
            {!validation.ok && (
              <ul className="models-issues">
                {validation.issues.map((i) => <li key={i.code} className={i.level}>{i.detail}</li>)}
              </ul>
            )}
          </article>
          <article className="models-card">
            <h2>Building &amp; weather</h2>
            <dl>
              <dt>Building</dt><dd>{b.label}</dd>
              <dt>IDF site</dt><dd>{b.idf_site_name} ({b.latitude}°, {b.longitude}°, UTC{b.time_zone_hours})</dd>
              <dt>EPW</dt><dd>{w?.station_label}</dd>
              <dt>Weather file</dt><dd className="mono">{w?.epw_file}</dd>
            </dl>
          </article>
          <article className="models-card models-wide">
            <h2>Control algorithm placement</h2>
            <table>
              <thead><tr><th>Role</th><th>Runs on</th><th>Implementation</th></tr></thead>
              <tbody>
                {config.algorithms.map((a) => (
                  <tr key={a.role}>
                    <th>{a.label}</th>
                    <td>{RUNS_ON_LABEL[a.runs_on]}</td>
                    <td>{a.implementation}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </article>
        </section>
      )}

      {pane === 'idf' && <CodePanel code={idf || 'Loading…'} language="idf" label="EnergyPlus IDF (working copy on twin host)" />}
      {pane === 'modelica' && <CodePanel code={mo || 'Loading…'} language="modelica" label="Modelica source (CDL thermostat)" />}
      {pane === 'cdl' && <CdlPane svg={svg} json={cdl} />}
      {error && <p className="bad">{error}</p>}
    </main>
  );
}

function HandoffNote() {
  return (
    <div className="models-alert" data-testid="handoff-monitor">
      Live handoff: <strong>read-only monitoring</strong>. Compare field data to the twin; relays stay manual and the service never writes to real equipment.
    </div>
  );
}

function CdlPane({ svg, json }: { svg: string; json: string }) {
  return (
    <div className="models-cdl">
      <div className="models-diagram" dangerouslySetInnerHTML={{ __html: svg }} aria-label="CDL block diagram" />
      <p className="note">Offline diagram from the course CDL JSON fixture. LBNL <code>modelica-json</code> can export CXF JSON-LD on a dev machine; this edge image ships the fixture instead.</p>
      <CodePanel code={json || 'Loading…'} language="json" label="CDL fixture JSON" />
    </div>
  );
}