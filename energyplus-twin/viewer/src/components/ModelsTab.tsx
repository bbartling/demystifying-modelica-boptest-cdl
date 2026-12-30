import { ScoreBadge } from './ScoreBadge';
import { useCallback, useEffect, useRef, useState } from 'react';
import type { TwinServer } from '../lib/twinServer';
import { MODE_LABEL, RUNS_ON_LABEL, STATUS_CLASS, type TwinProjectBundle } from '../lib/projectConfig';
import { CodePanel } from './CodePanel';
import { DiagramPane } from './DiagramPane';
import { PointChoice } from './hvac/PointChoice';
import { AirAndWater } from './hvac/Questions';
import { Equipment } from './workbench/Equipment';
import { ModelHistory } from './workbench/ModelHistory';
import { ModelImport } from './workbench/ModelImport';
import { RunHistory } from './workbench/RunHistory';

type Pane = 'topology' | 'import' | 'history' | 'runs' | 'equipment' | 'hvac' | 'idf' | 'modelica' | 'cdl';
const PANES: Record<Pane, string> = {
  topology: 'Where it runs', import: 'Import & check', history: 'History', runs: 'Runs', equipment: 'Equipment & points', hvac: 'Air & water', idf: 'IDF', modelica: 'Modelica house', cdl: 'CDL thermostat',
};

type Props = {
  server: TwinServer;
  first?: Pane;
  activeControllerId: string;
  activeControllerLabel: string;
};

export default function ModelsTab({ server, first = 'topology', activeControllerId, activeControllerLabel }: Props) {
  const [pane, setPane] = useState<Pane>(first);
  const [bundle, setBundle] = useState<TwinProjectBundle | null>(null);
  const [idf, setIdf] = useState('');
  const [mo, setMo] = useState('');
  const [moSvg, setMoSvg] = useState('');
  const [cdl, setCdl] = useState('');
  const [cdlSvg, setCdlSvg] = useState('');
  const [error, setError] = useState('');
  const lastRevision = useRef('');

  const invalidateSources = useCallback(() => {
    setIdf('');
    setMo('');
    setMoSvg('');
    setCdl('');
    setCdlSvg('');
  }, []);

  const refresh = useCallback(() => {
    void server
      .projectConfig(activeControllerId)
      .then((b) => {
        setBundle(b);
        if (b.model_revision && b.model_revision !== lastRevision.current) {
          lastRevision.current = b.model_revision;
          invalidateSources();
        }
      })
      .catch((e) => setError(String((e as Error).message)));
  }, [server, activeControllerId, invalidateSources]);

  useEffect(() => {
    refresh();
    const id = window.setInterval(refresh, 5000);
    return () => clearInterval(id);
  }, [refresh]);

  useEffect(() => {
    if (pane !== 'idf' || idf) return;
    void server.sourceText('idf').then(setIdf).catch((e) => setError(String((e as Error).message)));
  }, [pane, idf, server]);
  useEffect(() => {
    if (pane !== 'modelica' || mo) return;
    void Promise.all([server.sourceText('modelica'), server.sourceText('modelica_diagram')])
      .then(([text, diagram]) => {
        setMo(text);
        setMoSvg(diagram);
      })
      .catch((e) => setError(String((e as Error).message)));
  }, [pane, mo, server]);
  useEffect(() => {
    if (pane !== 'cdl' || cdl) return;
    void Promise.all([server.sourceText('cdl'), server.sourceText('cdl_diagram')])
      .then(([json, diagram]) => {
        setCdl(json);
        setCdlSvg(diagram);
      })
      .catch((e) => setError(String((e as Error).message)));
  }, [pane, cdl, server]);

  if (!bundle) return <main className="models-tab">{error || 'Loading model sources…'}</main>;

  const { config, site_weather_mismatch, validation, calibration, simulation_mode_status, building: buildingExtra } = bundle;
  const w = config.weather;
  const b = { ...config.building, ...buildingExtra };
  const weatherPath = w?.epw_path?.trim() || w?.epw_file?.trim() || '';
  const loc = bundle.location;
  const formatCoords = (lat?: number | null, lon?: number | null, tz?: number | null) => {
    if (lat != null && lon != null) {
      return `${lat}°, ${lon}°${tz != null ? ` · UTC${tz}` : ''}`;
    }
    return tz != null ? `UTC${tz}` : '';
  };
  const siteCoords = loc ? formatCoords(loc.latitude, loc.longitude, loc.time_zone_hours) : '';
  const siteLine = loc ? `${loc.site_label}${siteCoords ? ` · ${siteCoords}` : ''}` : b.site_display ?? b.idf_site_name ?? 'Site';
  const weatherStation = loc?.weather_station;
  const wxCoords = weatherStation
    ? formatCoords(weatherStation.latitude, weatherStation.longitude, weatherStation.time_zone_hours)
    : '';
  const weatherLine = weatherStation ? `${weatherStation.label}${wxCoords ? ` · ${wxCoords}` : ''}` : '';
  const lede = loc?.idf_site_placeholder
    ? 'Outdoor air comes from the EPW weather file below. The IDF Site:Location is a placeholder, so the site name and coordinates are taken from that EPW.'
    : weatherStation
      ? 'Site name and coordinates come from the IDF Site:Location. Outdoor air is still read from the EPW file; the weather station is listed separately when it differs.'
      : 'Site name and coordinates come from the IDF Site:Location. Outdoor air is read from the EPW weather file in the twin image.';

  return (
    <main className="models-tab" data-testid="models-tab">
      <nav className="models-subtabs" role="tablist" aria-label="Model sources">
        {(Object.keys(PANES) as Pane[]).map((p) => (
          <button key={p} type="button" role="tab" aria-selected={pane === p} data-testid={`models-${p}`} onClick={() => setPane(p)}>
            {PANES[p]}
          </button>
        ))}
      </nav>

      {site_weather_mismatch && (
        <div className="models-alert bad" role="alert" data-testid="weather-mismatch">
          {site_weather_mismatch.message}
        </div>
      )}
      {config.handoff.mode === 'monitor_readonly' && <HandoffNote />}

      {pane === 'topology' && (
        <section className="models-grid">
          <div className="models-row">
          <article className="models-card">
            <h2>Simulation mode</h2>
            <p><strong>{MODE_LABEL[config.simulation_mode]}</strong></p>
            <p className={`mode-flag ${simulation_mode_status.implemented_in_image ? 'good' : 'warn'}`} data-testid="mode-impl">
              {simulation_mode_status.label}
            </p>
            <dl>
              <dt>Active controller</dt><dd title={activeControllerId}>{activeControllerLabel}</dd>
              <dt>FMU required</dt><dd>{config.fmu_required ? 'yes (mixed mode)' : 'no'}</dd>
              <dt>Modelica in image</dt><dd>{config.modelica_solver_available ? 'yes' : 'no'}</dd>
            </dl>
            <dl>
              <dt>Mode config</dt>
              <dd className={validation.mode_configuration_ok ? 'good' : 'bad'}>{validation.mode_configuration_ok ? 'ok' : 'blocked'}</dd>
              <dt>Guideline 14 IDF</dt>
              <dd data-testid="calibration-status">
                {config.simulation_mode === 'modelica_only'
                  ? 'not scored (Modelica-only)'
                  : <ScoreBadge score={calibration.score} />}
              </dd>
            </dl>
            {!validation.mode_configuration_ok && (
              <ul className="models-issues">
                {validation.issues.map((i) => <li key={i.code} className={i.level}>{i.detail}</li>)}
              </ul>
            )}
          </article>
          <article className="models-card models-card-weather">
            <h2>Building &amp; weather</h2>
            <p className="models-lede">{lede}</p>
            <dl className="models-dl-wrap">
              <dt>Building</dt><dd>{b.display_name}</dd>
              <dt>IDF object</dt><dd>{b.idf_building_name}</dd>
              <dt>Location</dt><dd data-testid="site-location">{siteLine}</dd>
              {weatherLine ? (
                <>
                  <dt>Weather station</dt><dd data-testid="weather-station">{weatherLine}</dd>
                </>
              ) : null}
              {weatherPath ? (
                <>
                  <dt>Weather file</dt>
                  <dd className="weather-path" title={weatherPath}>
                    <span className="weather-path-text">{weatherPath}</span>
                  </dd>
                </>
              ) : null}
            </dl>
          </article>
          </div>
          <article className="models-card models-wide">
            <h2>Algorithms in this mode</h2>
            <table>
              <thead><tr><th>Role</th><th>Runs on</th><th>Status</th><th>Implementation</th></tr></thead>
              <tbody>
                {bundle.algorithms.map((a) => (
                  <tr key={`${a.role}-${a.controller_id ?? ''}`} className={STATUS_CLASS[a.runtime_status ?? ''] ?? ''}>
                    <th>{a.label}</th>
                    <td>{RUNS_ON_LABEL[a.runs_on ?? ''] ?? a.runs_on}</td>
                    <td>{a.status_label ?? a.runtime_status}</td>
                    <td>{a.implementation}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </article>
        </section>
      )}

      {pane === 'import' && <ModelImport server={server} />}
      {pane === 'history' && <ModelHistory server={server} />}
      {pane === 'runs' && <RunHistory server={server} />}
      {pane === 'equipment' && <><PointChoice server={server} /><Equipment server={server} /></>}
      {pane === 'hvac' && <AirAndWater server={server} onIdf={() => setPane('idf')} />}
      {pane === 'idf' && <CodePanel code={idf || 'Loading…'} language="idf" label="EnergyPlus IDF (working copy on twin host)" />}
      {pane === 'modelica' && (
        <>
          <DiagramPane
            svg={moSvg}
            note="Buildings.ThermalZones.Detailed.MixedAir plant (Lesson 15 finale): connect() edges among roo, weather, gains, infiltration, and ideal HVAC limits. Solving needs OpenModelica + Buildings on a worker."
          />
          <CodePanel code={mo || 'Loading…'} language="modelica" label="Modelica — Stage06_Plant (MixedAir detailed zone)" />
        </>
      )}
      {pane === 'cdl' && (
        <>
          <DiagramPane svg={cdlSvg} note="ASHRAE CDL thermostat (Lesson 2). Separate from the house Modelica plant." />
          <CodePanel code={cdl || 'Loading…'} language="json" label="CDL fixture JSON" />
        </>
      )}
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
