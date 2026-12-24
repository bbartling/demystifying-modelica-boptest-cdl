import type { Clock } from '../lib/controllers';
import type { Calls, RelayState, RelayView } from '../lib/relay';

const clockTime = (at: number | null) => (at === null ? '—' : new Date(at).toLocaleTimeString('en-US', { hour12: false }));
const BADGE: Record<RelayView['phase'], string> = { idle: 'read', pending: 'writing…', confirmed: '✓ confirmed', error: '✕ error' };

type Props = { state: RelayState; calls: Calls; clock: Clock; active: boolean; onArm: () => void; onRelease: () => void };

/** Real BACnet outputs. The value, the priority and the time are read back from the device after every write. */
export function TwinRelays({ state, calls, clock, active, onArm, onRelease }: Props) {
  return (
    <section className="card real relays" data-testid="relays" data-armed={state.armed}>
      <h2>Relays
        <button type="button" data-testid={state.armed ? 'relay-release' : 'relay-arm'} disabled={!state.armed && (!state.relays.length || clock === 'fast')}
          title={clock === 'fast' ? 'Relays follow the live clock only' : undefined} onClick={state.armed ? onRelease : onArm}>
          {state.armed ? 'Disarm' : 'Arm relays'}
        </button>
      </h2>
      {state.relays.map((r) => (
        <div key={r.role} className="relay" data-testid={`relay-${r.role}`} data-on={r.on === true}>
          <i />
          <span>{r.name}</span>
          <strong>{r.on === null ? '—' : r.on ? '1 ON' : '0 OFF'}</strong>
          <small>{r.role === 'heat' ? 'heat' : 'cool'} call {calls[r.role] ? 'on' : 'off'} · {r.slot === null ? 'no priority' : `priority ${r.slot}`} · {clockTime(r.readAt)}</small>
          <b className={r.phase} data-testid={`relay-${r.role}-badge`}>{BADGE[r.phase]}</b>
        </div>
      ))}
      <div role="status" className={state.error ? 'bad' : 'note'}>{state.error ? state.message : state.armed ? (active ? 'Armed' : 'Armed. Waits for Start.') : 'Disarmed'}</div>
    </section>
  );
}
