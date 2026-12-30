import type { Clock } from '../lib/controllers';
import type { RelayState } from '../lib/relay';

type Props = { state: RelayState; clock: Clock; onArm: () => void; onRelease: () => void };

/** Arm or disarm bench relays. Readouts live on the schematic; this is the safety gate only. */
export function RelayArmButton({ state, clock, onArm, onRelease }: Props) {
  if (!state.relays.length) return null;
  return (
    <span className="relay-arm-wrap" data-testid="relays" data-armed={state.armed} data-release={state.release}>
      <button
        type="button"
        data-testid={state.armed ? 'relay-release' : 'relay-arm'}
        disabled={!state.armed && (clock === 'fast' || state.release === 'pending')}
        title={clock === 'fast' ? 'Relays follow the live clock only' : undefined}
        onClick={state.armed ? onRelease : onArm}
      >
        {state.armed ? 'Disarm relays' : 'Arm relays'}
      </button>
      {state.error ? <span className="bad">{state.message}</span> : <span className="note" data-testid="relay-armed">{state.armed ? 'Armed' : state.release === 'pending' ? 'Releasing, not confirmed yet' : state.release === 'confirmed' ? 'Disarmed, outputs seen free' : state.release === 'unknown' ? 'Disarmed, release not confirmed' : 'Disarmed'}</span>}
    </span>
  );
}