import { useEffect, useState } from 'react';
import type { TwinSignals } from '../lib/liveTypes';
import { formatTemp, type UnitMode } from '../lib/units';
import { DURATIONS, STEPS_S, simClock, span, wallTime, type Duration, type Phase, type Progress, type SessionInfo } from '../lib/session';
import { centerOf, halfBand } from '../lib/setpoints';
import { SetpointStepper } from './SetpointStepper';

export type Mode = 'cdl' | 'baseline' | 'setback';
export type Reach = 'unknown' | 'checking' | 'ok' | 'bad';

type Props = {
  backend: 'flask' | 'nf';
  mode: Mode;
  heatSp: number;
  coolSp: number | null;
  /** One zone setpoint with heat and cool a degree either side, instead of two separate ones. */
  single: boolean;
  unit: UnitMode;
  /** The running session already uses the setpoints on screen. */
  applied: boolean;
  active: boolean;
  phase: Phase;
  phaseDetail: string;
  notice: { text: string; error: boolean } | null;
  signals: TwinSignals;
  info: SessionInfo | null;
  progress: Progress;
  duration: Duration;
  stepS: number;
  batch: number;
  msPerUpdate: number | null;
  url: string;
  urlProblem: string | null;
  reach: Reach;
  onUrl: (url: string) => void;
  onDuration: (d: Duration) => void;
  onStepS: (s: number) => void;
  onMode: (m: Mode) => void;
  onSingle: (on: boolean) => void;
  onZoneSetpoint: (c: number) => void;
  onSetpoint: (which: 'heat' | 'cool', c: number) => void;
  onStart: () => void;
  onPlayToggle: () => void;
  onStep: () => void;
  onRelease: () => void;
  onStop: () => void;
  onResetView: () => void;
  onFocusThermostat: () => void;
};

const phaseText: Record<Phase, string> = {
  offline: 'No connection',
  idle: 'Not started',
  starting: 'Starting BOPTEST…',
  ready: 'Ready · paused',
  stepping: 'Stepping…',
  running: 'Running',
  finished: 'Finished',
  stopping: 'Stopping…',
  error: 'Error',
};
const phaseColor: Record<Phase, string> = {
  offline: 'var(--bad)',
  idle: 'var(--muted)',
  starting: 'var(--warn)',
  ready: '#5bb8ff',
  stepping: 'var(--warn)',
  running: 'var(--ok)',
  finished: 'var(--accent-2)',
  stopping: 'var(--warn)',
  error: 'var(--bad)',
};

/** Seconds since the start button was pressed, so that a slow start does not look like a dead one. */
function Elapsed() {
  const [from] = useState(Date.now);
  const [now, setNow] = useState(from);
  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), 500);
    return () => clearInterval(id);
  }, []);
  return <span data-testid="elapsed">{Math.floor((now - from) / 1000)} s</span>;
}

export function ControlBar(props: Props) {
  const { phase, progress, duration, info, unit } = props;
  const waiting = phase === 'starting' || phase === 'stopping';
  const running = phase === 'running';
  const canStart = !waiting && !running && phase !== 'stepping' && phase !== 'offline' && !props.urlProblem;
  const canPlay = props.active && !waiting && phase !== 'finished' && phase !== 'offline';
  const highlight = canPlay ? 'play' : 'start';
  const updates = duration === 'continuous' ? null : Math.ceil((duration * 3600 - progress.elapsedS) / (props.stepS * Math.max(1, props.batch)));
  const slow = props.msPerUpdate !== null && props.msPerUpdate > 6000;

  return (
    <header
      id="twin-header"
      style={{
        position: 'fixed',
        top: 0,
        left: 0,
        right: 0,
        zIndex: 30,
        padding: '8px 12px',
        background: 'var(--bar-bg)',
        borderBottom: '1px solid var(--line)',
        fontSize: 12,
        display: 'grid',
        gap: 7,
      }}
    >
      <div style={row}>
        <div data-testid="phase" data-phase={phase} role="status" style={{ ...pill, borderColor: phaseColor[phase] }}>
          <span className={waiting || phase === 'stepping' ? 'twin-pulse' : undefined} style={{ ...dot, background: phaseColor[phase] }} />
          <strong>{phaseText[phase]}</strong>
          {waiting && <Elapsed key={phase} />}
          {(running || phase === 'stepping' || phase === 'ready') && info && <span style={{ color: 'var(--muted)' }}>step #{info.steps}</span>}
        </div>
        <button type="button" data-testid="start" style={highlight === 'start' && canStart ? primary : button(canStart)} disabled={!canStart} onClick={props.onStart}>
          {props.active ? 'Restart' : 'Start'}
        </button>
        <button
          type="button"
          data-testid="play"
          style={highlight === 'play' && !running ? primary : button(canPlay)}
          disabled={!canPlay}
          title={canPlay ? undefined : 'Press Start first'}
          onClick={props.onPlayToggle}
        >
          {running ? 'Pause' : 'Play'}
        </button>
        <button type="button" data-testid="step" style={button(canPlay && !running && phase !== 'stepping')} disabled={!canPlay || running || phase === 'stepping'} onClick={props.onStep}>
          Step
        </button>
        <button
          type="button"
          data-testid="stop"
          style={{
            ...button(!waiting && props.active),
            background: 'var(--stop-bg)',
            borderColor: 'var(--stop-border)',
            color: 'var(--stop-fg)',
            fontWeight: 600,
          }}
          disabled={waiting || !props.active}
          onClick={props.onStop}
        >
          Stop
        </button>

        <span style={divider} />
        {props.single || props.coolSp === null ? (
          <SetpointStepper
            id="zone-sp"
            label="Zone setpoint"
            color="#3dba9d"
            unit={unit}
            valueC={props.coolSp === null ? props.heatSp + (unit === 'F' ? 5 / 9 : 1) : centerOf({ heat: props.heatSp, cool: props.coolSp })}
            onChange={props.onZoneSetpoint}
          />
        ) : (
          <>
            <SetpointStepper id="heat-sp" label="Heat SP" color="#ff8a4c" unit={unit} valueC={props.heatSp} onChange={(c) => props.onSetpoint('heat', c)} />
            <SetpointStepper id="cool-sp" label="Cool SP" color="#5bb8ff" unit={unit} valueC={props.coolSp} onChange={(c) => props.onSetpoint('cool', c)} />
          </>
        )}
        <div style={{ lineHeight: 1.35, fontSize: 11 }}>
          <div data-testid="sp-exact">
            <span style={{ color: 'var(--call-heat)' }}>Heat {formatTemp(props.heatSp, unit)}</span>
            {props.coolSp !== null && (
              <>
                {' / '}
                <span style={{ color: 'var(--call-cool)' }}>Cool {formatTemp(props.coolSp, unit)}</span>
                <span style={{ color: 'var(--muted)' }}> (±{halfBand({ heat: props.heatSp, cool: props.coolSp }, unit).toFixed(1)} °{unit})</span>
              </>
            )}
          </div>
          <div style={{ color: props.applied ? 'var(--ok)' : props.active ? 'var(--warn)' : 'var(--muted)' }} data-testid="sp-state" data-applied={props.applied}>
            {props.applied ? 'in use' : props.active ? 'sending…' : 'used when you press Start'}
          </div>
        </div>
        {props.coolSp !== null && (
          <button type="button" data-testid="sp-mode" style={{ ...linkButton }} onClick={() => props.onSingle(!props.single)}>
            {props.single ? 'Set heat and cool separately' : 'Use one setpoint'}
          </button>
        )}
        <span style={{ marginLeft: 'auto', display: 'flex', gap: 8 }}>
          <button type="button" style={button(true)} data-testid="focus-thermostat" onClick={props.onFocusThermostat}>
            Thermostat
          </button>
          <button type="button" style={button(true)} data-testid="reset-view" onClick={props.onResetView}>
            Overview
          </button>
        </span>
      </div>

      <div style={row}>
        <div data-testid="sim-clock" style={{ minWidth: 104, fontFamily: 'ui-monospace, monospace', fontSize: 13 }} title="Simulated date and time">
          {props.active || phase === 'finished' ? simClock(info?.simS ?? null) : '— · --:--'}
        </div>
        <div
          role="progressbar"
          aria-label="Simulation progress"
          aria-valuenow={progress.percent ?? undefined}
          aria-valuemin={0}
          aria-valuemax={100}
          style={{ width: 130, height: 8, borderRadius: 4, background: 'var(--line)', overflow: 'hidden' }}
        >
          <div
            className={progress.percent === null && running ? 'twin-stripes' : undefined}
            style={{
              width: progress.percent === null ? (props.active ? '100%' : 0) : `${progress.percent}%`,
              height: '100%',
              background: progress.percent === null ? 'var(--accent)' : 'var(--accent-2)',
              transition: 'width .4s',
            }}
          />
        </div>
        <span data-testid="progress" style={{ minWidth: 122 }}>
          {progress.percent === null ? (
            `${span(progress.elapsedS)} simulated`
          ) : (
            <>
              <strong>{progress.percent}%</strong> · {span(progress.elapsedS)} of {duration} h
            </>
          )}
        </span>
        <label style={field}>
          Run
          <select data-testid="duration" value={String(duration)} onChange={(e) => props.onDuration(e.target.value === 'continuous' ? 'continuous' : (Number(e.target.value) as Duration))} style={ctl}>
            {DURATIONS.map((d) => (
              <option key={d.label} value={String(d.value)}>{d.label}</option>
            ))}
          </select>
        </label>
        <label style={field} title={props.active ? 'The step is fixed while a simulation is open. Restart to change it.' : 'Simulated time between two thermostat decisions'}>
          Step
          <select data-testid="step-s" value={props.stepS} disabled={props.active || waiting} onChange={(e) => props.onStepS(Number(e.target.value))} style={{ ...ctl, opacity: props.active || waiting ? 0.6 : 1 }}>
            {STEPS_S.some((s) => s.value === props.stepS) ? null : <option value={props.stepS}>{props.stepS} s</option>}
            {STEPS_S.map((s) => (
              <option key={s.value} value={s.value}>{s.label}</option>
            ))}
          </select>
        </label>
        <label style={field}>
          Control
          <select value={props.mode} onChange={(e) => props.onMode(e.target.value as Mode)} style={ctl}>
            <option value="cdl">CDL</option>
            <option value="baseline">Baseline</option>
            <option value="setback">Setback</option>
          </select>
        </label>
        {props.backend === 'nf' && props.active && (
          <button type="button" style={linkButton} onClick={props.onRelease} title="Give the setpoint back to the BOPTEST baseline schedule">
            Release
          </button>
        )}
        {props.backend === 'nf' && <ServerField url={props.url} problem={props.urlProblem} reach={props.reach} locked={props.active || waiting} onUrl={props.onUrl} />}
      </div>

      <div data-testid="message" style={{ minHeight: 16, color: props.notice?.error ? 'var(--bad)' : 'var(--text)' }}>
        {props.notice?.text ?? props.phaseDetail}
        {running && props.msPerUpdate !== null && (
          <span style={{ color: slow ? 'var(--warn)' : 'var(--muted)' }}>
            {' '}
            {props.batch > 1 ? `${props.batch} steps` : '1 step'} per update, about {(props.msPerUpdate / 1000).toFixed(1)} s each
            {updates !== null && updates > 0 ? ` · ${wallTime(updates * props.msPerUpdate)} left` : ''}
            {slow ? ' · slower than usual' : ''}
          </span>
        )}
      </div>
    </header>
  );
}

const reachText: Record<Reach, string> = { unknown: '', checking: 'checking…', ok: 'reachable', bad: 'no answer' };

function ServerField({ url, problem, reach, locked, onUrl }: { url: string; problem: string | null; reach: Reach; locked: boolean; onUrl: (u: string) => void }) {
  const [draft, setDraft] = useState<string | null>(null);
  const bad = Boolean(problem) || reach === 'bad';
  const color = bad ? 'var(--bad)' : reach === 'ok' ? 'var(--ok)' : 'var(--muted)';
  return (
    <label style={{ ...field, marginLeft: 'auto' }} title="Address of the PC that runs BOPTEST. The dot is checked from this browser.">
      BOPTEST server
      <input
        data-testid="boptest-url"
        value={draft ?? url}
        disabled={locked}
        placeholder="http://<PC running BOPTEST>:5000"
        spellCheck={false}
        onChange={(e) => setDraft(e.target.value)}
        onBlur={() => {
          if (draft !== null) onUrl(draft);
          setDraft(null);
        }}
        onKeyDown={(e) => e.key === 'Enter' && e.currentTarget.blur()}
        style={{ ...ctl, width: 176, cursor: 'text', borderColor: bad ? 'var(--bad)' : 'var(--line)', opacity: locked ? 0.7 : 1 }}
      />
      <span style={{ ...dot, background: color }} />
      <span data-testid="reach" style={{ color }}>{problem ?? reachText[reach]}</span>
    </label>
  );
}

const row: React.CSSProperties = { display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 8 };
const field: React.CSSProperties = { display: 'flex', alignItems: 'center', gap: 5, color: 'var(--muted)' };
const dot: React.CSSProperties = { width: 8, height: 8, borderRadius: '50%', flex: 'none' };
const pill: React.CSSProperties = { display: 'flex', alignItems: 'center', gap: 7, border: '1px solid', borderRadius: 999, padding: '4px 12px', whiteSpace: 'nowrap', background: 'var(--panel)' };
const divider: React.CSSProperties = { width: 1, height: 24, background: 'var(--line)' };
const ctl: React.CSSProperties = { background: 'var(--panel)', border: '1px solid var(--line)', borderRadius: 6, color: 'var(--text)', padding: '4px 8px', font: 'inherit' };
const button = (on: boolean): React.CSSProperties => ({ ...ctl, cursor: on ? 'pointer' : 'not-allowed', opacity: on ? 1 : 0.45 });
const primary: React.CSSProperties = {
  ...ctl,
  cursor: 'pointer',
  background: 'var(--accent)',
  borderColor: 'var(--link)',
  color: 'var(--start-fg)',
  fontWeight: 700,
};
const linkButton: React.CSSProperties = { background: 'none', border: 0, padding: 0, color: 'var(--accent)', font: 'inherit', fontSize: 11, cursor: 'pointer', textDecoration: 'underline' };
