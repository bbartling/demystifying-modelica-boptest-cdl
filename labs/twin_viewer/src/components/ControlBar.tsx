import type { TwinSignals } from '../lib/liveTypes';
import type { UnitMode } from '../lib/units';
import { SetpointStepper } from './SetpointStepper';

export type Mode = 'cdl' | 'baseline' | 'setback';

type Props = {
  backend: 'flask' | 'nf';
  mode: Mode;
  heatSp: number;
  coolSp: number | null;
  unit: UnitMode;
  /** The running session already uses the setpoints on screen. */
  applied: boolean;
  busy: boolean;
  notice: { text: string; error: boolean } | null;
  playing: boolean;
  signals: TwinSignals;
  stepCount: number;
  onMode: (m: Mode) => void;
  onSetpoint: (which: 'heat' | 'cool', c: number) => void;
  onStart: () => void;
  onPlayToggle: () => void;
  onStep: () => void;
  onRelease: () => void;
  onStop: () => void;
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
      <button type="button" style={btnPrimary} disabled={props.busy} onClick={props.onStart}>
        Start
      </button>
      <button type="button" style={btn} onClick={props.onPlayToggle}>
        {props.playing ? 'Pause' : 'Play'}
      </button>
      <button type="button" style={btn} onClick={props.onStep}>
        Step
      </button>
      {props.backend === 'nf' && (
        <button type="button" style={btn} onClick={props.onRelease} title="Give the setpoint back to the BOPTEST baseline schedule">
          Release SP
        </button>
      )}
      <button type="button" style={btnDanger} onClick={props.onStop}>
        Stop
      </button>
      <SetpointStepper id="heat-sp" label="Heat SP" color="#ff8a4c" unit={props.unit} valueC={props.heatSp} onChange={(c) => props.onSetpoint('heat', c)} />
      {props.coolSp !== null && (
        <SetpointStepper id="cool-sp" label="Cool SP" color="#5bb8ff" unit={props.unit} valueC={props.coolSp} onChange={(c) => props.onSetpoint('cool', c)} />
      )}
      <span data-testid="sp-state" style={{ color: props.applied ? 'var(--ok)' : 'var(--warn)', fontSize: 11 }}>
        {props.applied ? 'active' : 'not active yet'}
      </span>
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
      {props.notice && (
        <span role="status" style={{ color: props.notice.error ? '#ff9a9a' : 'var(--muted)', fontSize: 11 }}>{props.notice.text}</span>
      )}
      <button type="button" style={btn} data-testid="focus-thermostat" onClick={props.onFocusThermostat} title="Focus thermostat">
        Thermostat
      </button>
      <button type="button" data-testid="reset-view" style={{ ...btn, marginLeft: 'auto' }} onClick={props.onResetView} title="Reset view">
        Overview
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
