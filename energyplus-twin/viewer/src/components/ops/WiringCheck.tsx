import './ops.css';
import { useRef, useState } from 'react';
import { pinOf, pinProblem } from '../../lib/binding';
import { type Evidence, explain, type Made, simulateCall } from '../../lib/ops';
import { nfNow } from '../../lib/nfApi';
import { readOnly, readPath } from '../../lib/opsRead';
import type { PointBinding } from '../../lib/twinConfig';
import { formatTemp, inUnit, type UnitMode } from '../../lib/units';
import { Steps } from './StatusPanel';

type Role = 'heat' | 'cool';
const ROLES: Role[] = ['heat', 'cool'];
const NAME = { heat: 'Heating', cool: 'Cooling' };

/** The whole path from the setpoint to the terminal, read on request. Nothing on this page can switch an output. */
export default function WiringCheck({ e, bindings, unit }: { e: Evidence; bindings: PointBinding[]; unit: UnitMode }) {
  // The whole evidence of one moment. Old reads judged by the time of now would call a healthy service dead.
  const [checked, setChecked] = useState<Evidence | null>(null);
  const [busy, setBusy] = useState(false);
  const [made, setMade] = useState<Made | null>(null);
  const last = useRef<Record<Role, Record<string, { at: number; text: string }>>>({ heat: {}, cool: {} });
  const seen = checked ?? e;
  const at = checked?.now;
  const run = async () => {
    setBusy(true);
    const next = await readPath(bindings, readOnly());
    const now = Date.now();
    const all: Evidence = { ...e, ...next, now, deviceNow: nfNow() };
    for (const role of ROLES) for (const s of explain(role, all).steps) if (s.state === 'block') last.current[role][s.id] = { at: now, text: s.text };
    setChecked(all);
    setBusy(false);
  };
  return (
    <main className="ops-page" data-testid="wiring-check">
      <h1>Edge wiring check</h1>
      <p>Follows the path from the setpoint to the output terminal. It reads the platform and the device, and sends no command.</p>
      <div className="ops-actions">
        <button type="button" className="start" data-testid="run-checks" disabled={busy} onClick={() => void run()}>{busy ? 'Reading…' : 'Run read-only checks'}</button>
        <span className="note">{at ? `Everything below is as it was at ${new Date(at).toLocaleTimeString()}. Run the checks again for the state of now.` : 'Not run yet. Below is what the page already knows.'}</span>
      </div>
      <div className="ops-two">
        {ROLES.map((role) => {
          const x = explain(role, seen);
          const r = seen.relays[role];
          return (
            <section key={role} className="card" data-testid={`path-${role}`} data-first={x.first?.id ?? ''} data-code={x.first?.code ?? ''}>
              <h2>{NAME[role]}</h2>
              <p className={x.first?.state === 'block' ? 'warn' : ''}>{inUnit(x.answer, unit)}</p>
              <Steps steps={x.steps} first={x.first} now={seen.now} device={seen.deviceNow} unit={unit} last={last.current[role]} />
              {r?.point && pinProblem(r.point, r.pin) && (
                <details>
                  <summary>What a review would record</summary>
                  <p>Go to the device, make sure that this object switches the {NAME[role].toLowerCase()} terminal, and have this added to the line <code>{role}_call</code> of the bindings file. Then deploy the package again.</p>
                  <pre>{`"pin": ${JSON.stringify(pinOf(r.point), null, 1)}`}</pre>
                </details>
              )}
            </section>
          );
        })}
      </div>
      <section className="card">
        <h2>Simulate a call</h2>
        <p>A made temperature and a made relay in this browser. This shows how the thermostat decides. It does not test an output.</p>
        <div className="ops-actions">
          {ROLES.map((role) => <button key={role} type="button" data-testid={`simulate-${role}`} onClick={() => void simulateCall(role, e.page.requested).then(setMade)}>Simulate {role}</button>)}
        </div>
        {made && (
          <div data-testid="simulated" className="ops-made">
            <p><b>Simulated, nothing was sent.</b> Made zone {formatTemp(made.zone_c, unit)}. {made.read.during.present === 1 ? `Expected: ${NAME[made.role].toLowerCase()} call, the made relay reads on in slot ${made.read.during.slot}, and off after the release.` : `Expected a call, and there was none: ${made.steps.find((s) => s.state !== 'ok')?.text ?? ''}`}</p>
            <ol>{made.steps.map((s) => <li key={s.id}>{inUnit(s.text, unit)}</li>)}</ol>
          </div>
        )}
      </section>
      <section className="card">
        <h2>Real output test</h2>
        <button type="button" disabled data-testid="physical-test">Switch a real output</button>
        <p>Not available in this version. It needs its own review, a person at the isolated equipment, and a measurement at the terminal.</p>
      </section>
    </main>
  );
}
