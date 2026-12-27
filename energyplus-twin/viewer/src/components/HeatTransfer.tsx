import { useEffect, useState } from 'react';
import type { TwinServer } from '../lib/twinServer';
import './heat-transfer.css';

type Setting = { label: string; object: string; value: string; source: string; description: string };
type HeatTransferDoc = { sha256: string; engine_version: string; live_step_seconds: number; settings: Setting[] };

export default function HeatTransfer({ server }: { server: TwinServer }) {
  const [doc, setDoc] = useState<HeatTransferDoc | null>(null);
  const [error, setError] = useState('');
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    setDoc(null);
    setError('');
    fetch(server.url + '/api/model/heat-transfer', { cache: 'no-store', signal: controller.signal })
      .then(r => { if (!r.ok) throw new Error('HTTP ' + r.status); return r.json() as Promise<HeatTransferDoc>; })
      .then(setDoc)
      .catch(e => { if (!controller.signal.aborted) setError(String(e.message || e)); });
    return () => controller.abort();
  }, [server, attempt]);
  return <main className="heat-transfer" data-testid="heat-transfer">
    <header className="heat-intro">
      <div className="heat-kicker">Model guide · Physics</div>
      <h1>Heat transfer</h1>
      <p>Follow heat through the house and inspect the assumptions used by the active EnergyPlus model.</p>
      <a className="heat-link" href="?lab=physics">Explore the heat balance lab →</a>
    </header>
    <section className="heat-section">
      <h2>How the model moves heat</h2>
      <div className="heat-concepts">
        <article><span>01 · Envelope</span><h3>Conduction</h3><p>Heat moves through walls, roofs and floors as temperatures vary across their layers. Material conductivity, thickness and heat capacity affect the response.</p></article>
        <article><span>02 · Surfaces</span><h3>Convection &amp; radiation</h3><p>Surfaces exchange heat with zone air and other surfaces. Solar radiation and outdoor conditions change the surface heat balance.</p></article>
        <article><span>03 · Air</span><h3>Air exchange &amp; HVAC</h3><p>Infiltration and ventilation carry heat with moving air. Internal gains and HVAC delivery also contribute to the zone energy balance.</p></article>
      </div>
    </section>
    <section className="heat-section">
      <h2>Active model settings</h2>
      {error ? <p role="alert">Could not load model settings ({error}). <button onClick={() => setAttempt(n => n+1)}>Retry</button></p>
        : !doc ? <p role="status">Loading model settings…</p> : <>
          <div className="heat-meta"><span>EnergyPlus {doc.engine_version}</span><span>Live zone timestep <b>{doc.live_step_seconds} s</b></span></div>
          <p>These are global settings. Individual zones and surfaces can override them.</p>
          <p className="heat-sha">Working IDF SHA-256 <code>{doc.sha256}</code></p>
          <div className="heat-settings">{doc.settings.map((s, i) => <article key={s.object + i}>
            <div className="heat-setting-head"><h3>{s.label}</h3><span className={'heat-badge ' + (/default/i.test(s.source) ? 'heat-default' : '')}>{/default/i.test(s.source) ? s.source : 'Explicit IDF'}</span></div>
            <strong>{s.value}</strong><code>{s.object}</code><p>{s.description}</p>
          </article>)}</div>
        </>}
    </section>
    <section className="heat-section heat-note">
      <h2>Time steps and interpretation</h2>
      <p>The working IDF timestep controls the zone heat-balance calculation in the source model. The live twin uses a temporary copy with its own minute timestep. The communication interval controls how often the twin exposes a sample. EnergyPlus may also use shorter system timesteps for HVAC calculations.</p>
      <p>Results depend on the weather, schedules and model assumptions. A good monthly energy fit does not establish minute-level temperature accuracy. Check sensitivity and compare independent measurements before drawing field conclusions.</p>
      <a className="heat-link" href="?lab=calibration">Explore calibration and sensitivity →</a>
    </section>
  </main>;
}
