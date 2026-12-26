import type { Calls, RelayState } from '../lib/relay';

type Props = {
  state: RelayState;
  calls: Calls;
  paused: boolean;
  onArm: () => void;
  onRelease: () => void;
};

/** Bench relay outputs. Disarmed on every page load; the lamp shows what the device reports, not what was asked. */
export function RelayPanel({ state, calls, paused, onArm, onRelease }: Props) {
  return (
    <section
      data-testid="relay-panel"
      className="surface-float"
      style={{
        position: 'fixed',
        top: 'calc(var(--header) + 12px)',
        left: 12,
        zIndex: 20,
        width: 292,
        border: `1px solid ${state.armed ? 'var(--warn)' : 'var(--line)'}`,
        borderRadius: 10,
        padding: '10px 12px',
        fontSize: 12,
      }}
    >
      <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
        <strong>Bench relays</strong>
        <span data-testid="relay-armed" style={{ fontSize: 10, fontWeight: 700, color: state.armed ? 'var(--warn)' : 'var(--muted)' }}>
          {state.armed ? 'ARMED' : 'DISARMED'}
        </span>
        <button
          type="button"
          data-testid={state.armed ? 'relay-release' : 'relay-arm'}
          disabled={!state.armed && !state.relays.length}
          onClick={state.armed ? onRelease : onArm}
          style={{
            marginLeft: 'auto',
            borderRadius: 6,
            border: `1px solid ${state.armed ? 'var(--bad)' : 'var(--warn)'}`,
            background: 'transparent',
            color: 'var(--text)',
            padding: '4px 10px',
            cursor: 'pointer',
          }}
        >
          {state.armed ? 'Release relays' : 'Arm'}
        </button>
      </div>
      {state.relays.map((r) => (
        <div key={r.role} data-testid={`relay-${r.role}`} style={{ display: 'flex', alignItems: 'center', gap: 8, marginTop: 9 }}>
          <span
            style={{
              width: 14,
              height: 14,
              flex: 'none',
              borderRadius: '50%',
              background: r.on ? 'var(--call-heat)' : 'var(--relay-off)',
              boxShadow: r.on ? '0 0 10px 2px rgba(255,90,54,.8)' : 'none',
            }}
          />
          <div style={{ minWidth: 0, flex: 1 }}>
            <div style={{ whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }} title={r.label || r.name}>
              {r.label || r.name}
            </div>
            <div style={{ fontSize: 10, color: 'var(--muted)' }}>
              {r.role === 'heat' ? 'CDL heating call' : 'CDL cooling call'}: {calls[r.role] ? 'yes' : 'no'}
              {r.role === 'cool' ? ' (house model only heats)' : ''}
            </div>
          </div>
          <div style={{ textAlign: 'right' }}>
            <strong style={{ color: r.on ? 'var(--call-heat)' : 'var(--muted)' }}>{r.on === null ? '—' : r.on ? 'ON' : 'OFF'}</strong>
            <div style={{ fontSize: 10, color: 'var(--muted)', whiteSpace: 'nowrap' }}>{r.slot === null ? 'not held' : `priority ${r.slot}`}</div>
          </div>
        </div>
      ))}
      <div role="status" style={{ marginTop: 8, fontSize: 11, color: state.error ? 'var(--bad)' : 'var(--muted)' }}>
        {state.armed && paused && !state.error
          ? 'Simulation paused for 2 minutes: relays released. Press Play or Step.'
          : state.message || 'Read only until you arm them.'}
      </div>
    </section>
  );
}
