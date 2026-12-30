import type { TwinServer } from '../lib/twinServer';
import { EngineeringReport } from './workbench/EngineeringReport';
import { PhysicsSettings } from './workbench/PhysicsSettings';
import './heat-transfer.css';

export default function HeatTransfer({ server }: { server: TwinServer }) {
  return <main className="heat-transfer" data-testid="heat-transfer">
    <header className="heat-intro">
      <div className="heat-kicker">Model guide · Physics</div>
      <h1>Heat transfer</h1>
      <p>Follow heat through the building and inspect the assumptions used by the active EnergyPlus model.</p>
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
      <PhysicsSettings key={server.url} server={server} />
    </section>
    <section className="heat-section">
      <h2>What to change, and what to leave alone</h2>
      <EngineeringReport key={server.url} server={server} />
    </section>
    <section className="heat-section heat-note">
      <h2>Time steps and interpretation</h2>
      <p>The working IDF timestep controls the zone heat-balance calculation in the source model. The live twin uses a temporary copy with its own minute timestep. The communication interval controls how often the twin exposes a sample. EnergyPlus may also use shorter system timesteps for HVAC calculations.</p>
      <p>Results depend on the weather, schedules and model assumptions. A good monthly energy fit does not establish minute-level temperature accuracy. Check sensitivity and compare independent measurements before drawing field conclusions.</p>
      <a className="heat-link" href="?lab=calibration">Explore calibration and sensitivity →</a>
    </section>
  </main>;
}
