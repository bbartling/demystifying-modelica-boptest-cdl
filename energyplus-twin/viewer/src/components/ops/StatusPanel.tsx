import './ops.css';
import { ago, edgeAlive, type Evidence, explain, type Explanation, lastSeen, type OpsStep } from '../../lib/ops';
import type { RealPoint } from '../../lib/useRealPoints';
import { formatTemp, inUnit, type UnitMode } from '../../lib/units';

const MARK = { ok: '✓', block: '✕', idle: '–', unknown: '?' } as const;
const RELEASE: Record<string, string> = { confirmed: 'Confirmed', pending: 'Not confirmed yet', unknown: 'Not known', other_holder: 'Confirmed, another program holds the output' };
const SAY = { ok: 'fine', block: 'stops it here', idle: 'nothing to do', unknown: 'not known' } as const;
const CHAIN: [keyof Explanation['chain'], string][] = [['requested', 'Requested'], ['called', 'Called'], ['leased', 'Leased output'], ['confirmed', 'BACnet reads on'], ['physical', 'Physically measured']];
const onOff = (v: boolean | null) => (v === null ? 'known to be on or off' : v ? 'on' : 'off');
const yes = (v: boolean | null) => (v === null ? 'unknown' : v ? 'yes' : 'no');

/** `device`: the same moment by the clock of the device, which stamps what comes from it. */
export function Steps({ steps, first, now, device = now, unit, last = {} }: { steps: OpsStep[]; first: OpsStep | null; now: number; device?: number; unit: UnitMode; last?: Record<string, { at: number; text: string }> }) {
  return (
    <ol className="ops-steps">
      {steps.map((s) => (
        <li key={s.id} data-state={s.state} data-code={s.code} data-first={s === first || undefined}>
          <i aria-hidden="true">{MARK[s.state]}</i>
          <div>
            <b>{s.title}</b> <span className="ops-say">{s.state === 'block' && s !== first ? 'also not met' : SAY[s.state]}</span>
            <p>{inUnit(s.text, unit)}</p>
            <small>{s.source}{s.at ? `, ${ago(s.at, DEVICE.has(s.id) || s.source === 'edge service' ? device : now)}` : ''}{last[s.id] ? ` · last problem ${ago(last[s.id].at, now)}: ${inUnit(last[s.id].text, unit)}` : ''}</small>
          </div>
        </li>
      ))}
    </ol>
  );
}

const DEVICE = new Set(['priority', 'present', 'physical']);
function Role({ x, e, unit }: { x: Explanation; e: Evidence; unit: UnitMode }) {
  const name = x.role === 'heat' ? 'heating' : 'cooling';
  const unread = e.host === 'edge' && x.chain.confirmed === null;
  return (
    <section data-testid={`why-${x.role}`} data-code={x.first?.code ?? ''}>
      <p className={`ops-answer ${x.first?.state === 'block' ? 'warn' : ''}`}>{inUnit(x.answer, unit)}</p>
      <ul className="ops-chain" aria-label="What is known">
        {CHAIN.map(([k, label]) => <li key={k} data-is={yes(x.chain[k])} title={x.chain[k] !== null ? undefined : k === 'confirmed' ? x.doubt.read : k === 'physical' ? x.doubt.physical : undefined}>{k === 'confirmed' && x.simulated ? 'Simulated relay reads on' : label}: <b>{yes(x.chain[k])}</b></li>)}
      </ul>
      <details open={unread}><summary>Why is {name} {e.host === 'edge' ? <>{unread && 'not '}{onOff(x.chain.confirmed)}</> : 'on or off'}? All {x.steps.length} steps</summary><Steps steps={x.steps} first={x.first} now={e.now} device={e.deviceNow} unit={unit} /></details>
    </section>
  );
}

/** Setpoint to terminal in one place. The same component beside the thermostat and beside the schematic. It only shows. */
export function StatusPanel({ e, unit, real, open, onCheck }: { e: Evidence; unit: UnitMode; real?: RealPoint; open: boolean; onCheck?: () => void }) {
  const [heat, cool] = [explain('heat', e), explain('cool', e)];
  const p = e.page, device = e.deviceNow ?? e.now;
  const s = e.edge;
  const t = (c: number | null | undefined) => (c === null || c === undefined ? 'no value' : formatTemp(c, unit));
  const by = heat.by;
  const sp = by === 'edge' && s ? { heat: s.setpoints.heat_c, cool: s.setpoints.cool_c } : p.requested;
  const outputs = (['heat', 'cool'] as const).flatMap((role) => { const r = e.relays[role]; return r?.point ? [[role, r] as const] : []; });
  return (
    <details className="ops-panel" data-testid="status-panel" open={open}>
      <summary>Status{e.host === 'edge' && (heat.first?.state === 'block' || cool.first?.state === 'block') ? <span className="warn"> · something is in the way</span> : ''}</summary>
      <Role x={heat} e={e} unit={unit} />
      <Role x={cool} e={e} unit={unit} />
      <dl>
        <dt>Requested</dt><dd>heat {t(sp.heat)}, cool {t(sp.cool)}</dd>
        <dt>Applied</dt><dd>{by === 'edge' ? (edgeAlive(s, device) ? `the same, ${s!.setpoints.source}` : 'not known') : !p.active ? 'no run' : p.applied ? 'the same' : 'not yet'}</dd>
        <dt>Band</dt><dd>± {unit === 'F' ? '0.9 °F' : '0.5 K'} around each setpoint</dd>
        <dt className="sim">Simulated zone</dt><dd className="sim" data-testid="status-sim">{t(p.simZone.c)}{p.simZone.at ? <small> step {ago(p.simZone.at, e.now)}</small> : ''}</dd>
        {e.host === 'edge' && <><dt className="real">Real zone</dt><dd className="real" data-testid="status-real">{real ? <>{t(real.value)}<small> {real.value === null && real.last !== null ? `${real.error}, last ${t(real.last)} ` : ''}{real.at ? ago(real.at, device) : real.error}{real.unit ? `, sensor unit ${real.unit}, offset none` : ''}</small></> : 'no sensor is set'}</dd></>}
        <dt>Temperature used</dt><dd>{by === 'edge' && s ? s.zone.source : 'simulated house'}</dd>
        <dt>Controller</dt><dd>{by === 'edge' ? `Edge service, ${s!.mode} mode` : `${p.controller}${p.controls ? '' : ', watching'}`}</dd>
        {e.host === 'edge' && <><dt>Edge service</dt><dd data-testid="status-edge">{s ? `${s.mode} mode, last minute ${ago(s.tick_at, device)}, ${s.counts.missed} missed` : e.edgeError ? `not known: ${e.edgeError}` : 'has stored nothing'}</dd></>}
        {e.host === 'edge' && s?.comparison && <><dt>Comparison</dt><dd data-testid="status-comparison" data-state={s.comparison.state} className={s.comparison.state === 'ready' ? undefined : 'warn'}>{s.comparison.text}</dd></>}
        {e.host === 'edge' && s?.release && <><dt>Last release</dt><dd data-testid="status-release" data-state={s.release.state} className={s.release.state === 'confirmed' ? undefined : 'warn'}>{RELEASE[s.release.state] ?? 'not known'}, {ago(s.release.at, device)}. {s.release.text}</dd></>}
        <dt>Run</dt><dd><code>{p.runId?.slice(0, 8) ?? 'none'}</code> {p.runText}</dd>
        {outputs.map(([role, r]) => (
          <div key={role} className="ops-out" data-testid={`status-${role}-output`}>
            <dt>{role === 'heat' ? 'Heating' : 'Cooling'} output</dt>
            <dd>{r.point!.name} · {r.point!.protocolId}{r.read?.at ? <small> read {ago(r.read.at, device)}: {r.read.present === 1 ? 'on' : r.read.present === 0 ? 'off' : 'no value'}, {r.read.slot ? `priority ${r.read.slot}` : 'no priority in use'}</small> : <small> not read</small>}</dd>
          </div>
        ))}
        {e.host === 'edge' && ([heat, cool] as const).map((x) => { const f = e.feedback[x.role]; return f && (
          <div key={x.role} className="ops-out" data-testid={`status-${x.role}-measured`}>
            <dt>{x.role === 'heat' ? 'Heating' : 'Cooling'} measured</dt>
            <dd>{f.name}{f.point?.protocolId ? ` · ${f.point.protocolId}` : ''}<small> last {lastSeen(f)}{f.at ? `, ${ago(f.at, device)}` : ''}{x.doubt.physical ? `. No proof: ${x.doubt.physical}` : ''}</small></dd>
          </div>
        ); })}
      </dl>
      {onCheck && <button type="button" data-testid="open-wiring" onClick={onCheck}>Open commissioning</button>}
    </details>
  );
}
