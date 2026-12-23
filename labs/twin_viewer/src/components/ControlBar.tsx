import type { TwinSignals } from '../lib/liveTypes';

export type Mode = 'cdl' | 'baseline' | 'setback';

type Props = {
  backend: 'flask' | 'nf';
  mode: Mode;
  heatSp: number;
  playing: boolean;
  signals: TwinSignals;
  stepCount: number;
  onMode: (m: Mode) => void;
  onHeatSp: (v: number) => void;
  onStart: () => void;
  onPlayToggle: () => void;
  onStep: () => void;
  onRelease: () => void;
  onStop: () => void;
  onWriteSp: () => void;
  onResetView: () => void;
  onFocusThermostat: () => void;
};

const dotColor = { ok: 'var(--ok)', warn: 'var(--warn)', bad: 'var(--bad)', off: 'var(--muted)' };

export function ControlBar(props: Props) {
  const s = props.signals;
  return (
    <header
      style={{
        position: 'fixed',
        top: 0,
        left: 0,
        right: 0,
        zIndex: 20,
        display: 'flex',
        flexWrap: 'wrap',
        alignItems: 'center',
        gap: 8,
        padding: '8px 12px',
        background: 'rgba(15,20,25,.94)',
        borderBottom: '1px solid var(--line)',
        fontSize: 12,
      }}
    >
      <span
        title={s.status}
        style={{
          width: 8,
          height: 8,
          borderRadius: '50%',
          background: dotColor[s.statusDot],
          boxShadow: s.statusDot === 'ok' ? '0 0 6px var(--ok)' : undefined,
        }}
      />
      <select value={props.mode} onChange={(e) => props.onMode(e.target.value as Mode)} style={ctl}>
        <option value="cdl">CDL</option>
        <option value="baseline">Baseline</option>
        <option value="setback">Setback</option>
      </select>
      <button type="button" style={btnPrimary} onClick={props.onStart}>
        Start
      </button>
      <button type="button" style={btn} onClick={props.onPlayToggle}>
        {props.playing ? 'Pause' : 'Play'}
      </button>
      <button type="button" style={btn} onClick={props.onStep}>
        Step
      </button>
      {props.backend === 'nf' && (
        <button type="button" style={btn} onClick={props.onRelease}>
          Release
        </button>
      )}
      <button type="button" style={btnDanger} onClick={props.onStop}>
        Stop
      </button>
      <label style={{ display: 'flex', alignItems: 'center', gap: 4, color: 'var(--muted)' }}>
        Heat SP
        <input
          type="number"
          step={0.5}
          value={props.heatSp}
          onChange={(e) => props.onHeatSp(Number(e.target.value))}
          style={input}
        />
      </label>
      <button type="button" style={btn} onClick={props.onWriteSp}>
        SP
      </button>
      <span style={{ color: 'var(--muted)', fontFamily: 'monospace', marginLeft: 4 }}>
        {(() => {
          const parts: string[] = [];
          if (s.status === 'idle' && s.zoneC === null && props.stepCount === 0) return 'idle';
          if (s.stepLabel && s.stepLabel !== '—') parts.push(s.stepLabel);
          if (s.hpKw !== null && Number.isFinite(s.hpKw)) parts.push(`${s.hpKw.toFixed(2)} kW`);
          if (props.stepCount > 0) parts.push(`#${props.stepCount}`);
          return parts.length ? parts.join(' · ') : s.status;
        })()}
      </span>
      <button type="button" style={btn} data-testid="focus-thermostat" onClick={props.onFocusThermostat} title="Focus thermostat">
        ⌕
      </button>
      <button type="button" style={{ ...btn, marginLeft: 'auto' }} onClick={props.onResetView} title="Reset view">
        ↺
      </button>
    </header>
  );
}

const ctl: React.CSSProperties = {
  background: 'var(--panel)',
  border: '1px solid var(--line)',
  borderRadius: 6,
  color: 'var(--text)',
  padding: '4px 8px',
};
const btn: React.CSSProperties = { ...ctl, cursor: 'pointer' };
const btnPrimary: React.CSSProperties = { ...btn, background: '#0369a1', borderColor: '#0284c7' };
const btnDanger: React.CSSProperties = { ...btn, borderColor: '#7f1d1d' };
const input: React.CSSProperties = { width: 48, ...ctl, padding: '3px 6px' };