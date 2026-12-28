import type { Identity } from '../lib/identity';
import type { Run, Sample } from '../lib/twinServer';

const short = (sha: string | null) => (sha ? sha.slice(0, 12) : 'of the bundled house');

/** Model, weather file and score, on every page that shows values. */
export function ModelLine({ identity, failed, children }: { identity: Identity | null; failed: boolean; children?: React.ReactNode }) {
  return (
    <div className="model-line" data-testid="model-line" role="status">
      {identity ? <>
        <span>{identity.kind === 'run' ? 'Model of this run' : 'Active model'} <code>{identity.version_id}</code></span>
        <span>Weather <code>{short(identity.weather_sha256)}</code></span>
        {children}
      </> : <span>{failed ? 'The server does not say which model it has' : 'Asking which model this is…'}</span>}
    </div>
  );
}

/** For a building without a drawing: its zones and the simulated values by name. */
export function BuildingView({ identity, run, sample, onEquipment }: { identity: Identity; run: Run | null; sample: Sample | null; onEquipment: () => void }) {
  const rows = Object.entries(sample ?? {});
  return (
    <main className="building-view" data-testid="building-view">
      <h1>{identity.drawing.zones.length} {identity.drawing.zones.length === 1 ? 'zone' : 'zones'}: {identity.drawing.zones.join(', ')}</h1>
      <p>There is no drawing of this building: {identity.drawing.reason}.</p>
      <button type="button" onClick={onEquipment}>Show zones, equipment and points</button>
      {rows.length > 0 ? (
        <table>
          <caption>Simulated by EnergyPlus in run {run?.run_id.slice(0, 8)}. No value here was measured.</caption>
          <thead><tr><th>Point</th><th>Simulated</th></tr></thead>
          <tbody>{rows.map(([k, v]) => <tr key={k}><th><code>{k}</code></th><td>{v === null ? 'missing' : Number(v.toFixed(3))}</td></tr>)}</tbody>
        </table>
      ) : <p>No values yet. Press Start.</p>}
    </main>
  );
}
