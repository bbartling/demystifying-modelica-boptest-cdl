import './ops.css';
import './commissioning.css';
import { useState } from 'react';
import { authorization, type Fault, FAULTS, type Links, MODES, modeOf, points, relayTest, sequence, type Status, type TestResult, tiles } from '../../lib/commissioning';
import { ago, type Evidence } from '../../lib/ops';
import type { RealPoint } from '../../lib/useRealPoints';
import type { PointBinding } from '../../lib/twinConfig';
import { inUnit, type UnitMode } from '../../lib/units';
import { pinProblem } from '../../lib/binding';
import WiringCheck from './WiringCheck';

type Role = 'heat' | 'cool';
const ROLES: Role[] = ['heat', 'cool'];
const NAME = { heat: 'Heating', cool: 'Cooling' };
const MARK = { ok: '✓', block: '✕', idle: '–', unknown: '?' } as const;
const SAY = { ok: 'in order', block: 'look here', idle: 'nothing to do', unknown: 'not known' } as const;

/** Bringing an edge device into service, on one page. It reads, it tests with made relays in this browser, and it can not switch an output. */
export default function Commissioning({ e, links, bindings, unit, zone }: { e: Evidence; links: Links; bindings: PointBinding[]; unit: UnitMode; zone?: RealPoint }) {
  const [tests, setTests] = useState<TestResult[]>([]);
  const [fault, setFault] = useState<Fault>('none');
  const s = e.edge as Status | null;
  const mode = modeOf(s);
  const pin = bindings.find((b) => b.id === 'zone_temp')?.pin;
  const rows = points(e, zone ? { name: zone.name, value: zone.value, error: zone.error, reviewed: !zone.point ? 'not found' : !pin ? 'nobody has confirmed where it is' : pinProblem(zone.point, pin) || null } : null);
  const run = async (role: Role) => { const got = await relayTest(role, fault, e.page.requested); setTests((old) => [got, ...old].slice(0, 12)); };
  const field = authorization(e, links, tests);
  const newest = tests[0];
  return (
    <main className="ops-page comm" data-testid="commissioning">
      <h1>Commissioning</h1>
      <p>Bring this device into service step by step. The page reads and explains. It sends no command.</p>
      <ol className="comm-modes" aria-label="Mode of the edge service" data-testid="comm-modes" data-mode={mode ?? 'unknown'}>
        {(['shadow', 'bench', 'field'] as const).map((m) => <li key={m} data-tone={MODES[m].tone} aria-current={m === mode ? 'true' : undefined}><b>{MODES[m].name}{m === mode ? ' · now' : ''}</b><span>{MODES[m].output}{m === 'field' && s?.field_outputs === false ? ' Switched off in the code of this version.' : ''}</span></li>)}
      </ol>
      {!mode && <p className="warn">The mode is not known, because the service has stored no status{e.edgeError ? `: ${e.edgeError}` : ''}.</p>}

      <section aria-labelledby="comm-1">
        <h2 id="comm-1">1. Is everything there?</h2>
        <ul className="comm-tiles">
          {tiles(e, links).map((t) => <li key={t.id} data-testid={`tile-${t.id}`} data-state={t.state}><span>{t.title}</span><b><i aria-hidden="true">{MARK[t.state]}</i> {t.value}</b><small><span className="comm-say">{SAY[t.state]}. </span>{t.text}</small></li>)}
        </ul>
      </section>

      <section aria-labelledby="comm-2">
        <h2 id="comm-2">2. Is each point the right one?</h2>
        <div className="comm-wide"><table data-testid="comm-points">
          <thead><tr><th scope="col">Point</th><th scope="col">Name on the platform</th><th scope="col">Found</th><th scope="col">Review</th><th scope="col">Now</th></tr></thead>
          <tbody>{rows.map((r) => <tr key={r.id} data-point={r.id} data-state={r.state}><th scope="row"><i aria-hidden="true">{MARK[r.state]}</i> {r.what}</th><td data-label="Name">{r.name}</td><td data-label="Found">{r.found}</td><td data-label="Review">{r.reviewed}</td><td data-label="Now">{inUnit(r.value, unit)}</td></tr>)}</tbody>
        </table></div>
      </section>

      <section aria-labelledby="comm-3">
        <h2 id="comm-3">3. From the setpoint to the equipment</h2>
        <p>Each link has its own evidence. A command is not a closed contact.</p>
        {ROLES.map((role) => (
          <div key={role} className="comm-chain" data-testid={`chain-${role}`}>
            <h3>{NAME[role]}</h3>
            <ol>{sequence(role, e).map((l) => <li key={l.id} data-link={l.id} data-state={l.state}><b><i aria-hidden="true">{MARK[l.state]}</i> {l.title}</b><p>{inUnit(l.text, unit)}</p>{l.where && <small>{l.where}</small>}</li>)}</ol>
          </div>
        ))}
        <WiringCheck e={e} bindings={bindings} unit={unit} />
      </section>

      <section aria-labelledby="comm-4" className="card comm-sim">
        <h2 id="comm-4">4. Relay test, simulated</h2>
        <p>A made temperature, a made relay and a made contact in this browser. The decision is the one that runs on the device. Put a fault in and see how it would look.</p>
        <div className="ops-actions">
          <label>What is wrong <select data-testid="fault" value={fault} onChange={(x) => setFault(x.target.value as Fault)}>{Object.entries(FAULTS).map(([k, t]) => <option key={k} value={k}>{t}</option>)}</select></label>
          {ROLES.map((role) => <button key={role} type="button" data-testid={`simulate-${role}`} onClick={() => void run(role)}>Test {NAME[role].toLowerCase()}</button>)}
        </div>
        {newest && (
          <div data-testid="simulated" data-passed={newest.passed}>
            <p><b>Simulated, nothing was sent.</b> {NAME[newest.role]}, {FAULTS[newest.fault].toLowerCase()}: {newest.passed ? 'every link followed.' : `it stops at "${newest.rows.find((r) => r.state !== 'ok')!.title}".`}</p>
            <ol className="ops-steps">{newest.rows.map((r) => <li key={r.id} data-state={r.state}><i aria-hidden="true">{MARK[r.state]}</i><div><b>{r.title}</b><p>{inUnit(r.text, unit)}</p></div></li>)}</ol>
            <p>{newest.diagnosis}</p><p><b>{newest.advice}</b></p>
          </div>
        )}
      </section>

      <section aria-labelledby="comm-5" className="card comm-real">
        <h2 id="comm-5">5. Real output</h2>
        <p>Every condition has to be proved. One that is not known counts as not met.</p>
        <ul className="ops-steps" data-testid="guards">{field.guards.map((g) => { const st = g.ok === true ? 'ok' : g.ok === false ? 'block' : 'unknown'; return <li key={g.id} data-guard={g.id} data-state={st}><i aria-hidden="true">{MARK[st]}</i><div><b>{g.title}</b><p>{g.text}</p></div></li>; })}</ul>
        <button type="button" disabled data-testid="physical-test">Switch a real output</button>
        <p>Not available in this version, whatever the list says. It needs a separate approval, a program that is built for it, and a person at the isolated equipment.</p>
      </section>
      {s?.health && <p className="note">Health of the device as it was {ago(s.health.at, e.deviceNow ?? e.now)}.</p>}
    </main>
  );
}
