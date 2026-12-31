import type { ForecastRow } from '../../lib/forecast';
import { pageForCall } from '../../lib/operator';
import type { TwinServer } from '../../lib/twinServer';
import { useKept } from './useKept';

export type Start = { version_id: string; sha256: string; path: 'calibrated import' | 'fresh model'; next: { call: string; why: string }; statement: string };
export type Goto = { page: 'import' | 'history' | 'forecast' | 'calibrate' | 'watch' };
const LINK: Record<Goto['page'], string> = { import: 'Open Import & check', history: 'Open History', forecast: 'Open Forecast', calibrate: 'Open Calibrate', watch: 'Open Watch' };

const PATHS: { path: Start['path']; title: string; text: string; steps: [string, Goto['page']][] }[] = [
  { path: 'calibrated import', title: 'I have a calibrated model and its evidence', text: 'Its settings stay as they are. The claimed score counts only after this server has repeated it.', steps: [
    ['Bring in the model, its weather file and the bills or reports, and mark it as calibrated.', 'import'], ['Check it with EnergyPlus and publish it.', 'import'], ['Forecast a recorded day.', 'forecast'], ['Name healthy days and watch the building.', 'watch']] },
  { path: 'fresh model', title: 'I have a new EnergyPlus file', text: 'Nobody has compared it with a real building, so it has no score yet.', steps: [
    ['Bring in the file and mark it as new.', 'import'], ['Check it with EnergyPlus and publish it.', 'import'], ['Compare it with bills and fit what they can tell.', 'calibrate'], ['Forecast a recorded day.', 'forecast'], ['Name healthy days and watch the building.', 'watch']] },
];

/** Two ways to begin, and what the server says comes next for the model that is active now. */
export function FirstSteps({ server, round, forecasts, onGoto }: { server: TwinServer; round: string; forecasts: ForecastRow[]; onGoto: (g: Goto['page']) => void }) {
  const { doc, error, loading } = useKept<Start>(server, '/api/calibration/start', round);
  const page = doc && pageForCall(doc.next.call), mine = doc && forecasts.some((f) => f.model.sha256 === doc.sha256 && f.state === 'done');
  return (
    <div className="op-steps" data-testid="op-steps">
      <section className="wb-box">
        <h4>Next for the active model{doc && <> <code>{doc.version_id}</code></>}</h4>
        {loading && <p className="wb-muted" role="status">Asking the server…</p>}
        {error && !doc && <p className="wb-warn">{error}</p>}
        {doc && <><p>Calibration: {doc.next.why}.</p>
          {page ? <button type="button" data-testid="op-next-step" onClick={() => onGoto(page)}>{LINK[page]}</button> : <p>This step has no page yet. Call <code>{doc.next.call}</code></p>}
          <p>Forecast: {mine ? 'there is a finished one.' : 'there is none with this model.'}</p>
          <button type="button" onClick={() => onGoto(mine ? 'watch' : 'forecast')}>{LINK[mine ? 'watch' : 'forecast']}</button></>}
      </section>
      <div className="op-paths">{PATHS.map((p) => (
        <section key={p.path} className="wb-box" data-current={doc?.path === p.path}>
          <h4>{p.title}</h4>{doc?.path === p.path && <span className="fc-tag ok">The active model came this way</span>}
          <p>{p.text}</p>
          <ol>{p.steps.map(([text, to]) => <li key={text}><span>{text}</span> <button type="button" className="wb-link" onClick={() => onGoto(to)}>{LINK[to]}</button></li>)}</ol>
        </section>
      ))}</div>
    </div>
  );
}
