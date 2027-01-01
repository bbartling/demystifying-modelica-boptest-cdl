import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { HouseScene } from './components/HouseScene';
import { ControlBar, type Mode, type Reach } from './components/ControlBar';
import { UnitWidget } from './components/UnitWidget';
import { Legend } from './components/Legend';
import { CompareChart, type SimPoint } from './components/CompareChart';
import { BenchPill } from './components/BenchPill';
import { RelayPanel } from './components/RelayPanel';
import { loadGeometry, type GeometryJson } from './lib/geometry';
import { loadEpResults, type EpResults } from './lib/epResults';
import type { TwinSignals } from './lib/liveTypes';
import { emptySignals } from './lib/liveTypes';
import { flaskCommand, flaskLivePoll, flaskStart } from './lib/flaskApi';
import {
  readAllPoints,
  selectPoints,
  viewFromSelected,
  loadBinding,
  saveBindingFromResult,
  findBenchPoint,
  fetchPointHistory,
  BENCH_LAYER_DEFAULT,
  type HistoryPoint,
} from './lib/nfApi';
import { runHookOnce } from './lib/nfHook';
import { cFromRaw, formatTemp, Units } from './lib/units';
import { setUnits, useUnits } from './lib/useUnits';
import { aroundSetpoint, moveSetpoint, type Setpoints } from './lib/setpoints';
import {
  batchSteps,
  cleanUrl,
  errorText,
  friendlyError,
  isDead,
  localhostTrap,
  phaseOf,
  progressOf,
  type Duration,
  type FanState,
  type Phase,
  type SessionInfo,
} from './lib/session';
import { loadConfig, type PointBinding } from './lib/twinConfig';
import { gateCalls, relayConfig, RelayController, type RelayState } from './lib/relay';

type HookResult = {
  sample_id?: number;
  cool_sp_c?: number;
  points?: Record<string, number | null>;
  testid?: string | null;
  start_time_s?: number | null;
  sim_time_s?: number | null;
  step_s?: number | null;
  steps?: number;
  fan?: FanState;
};
type Action = 'start' | 'step' | 'stop' | 'setpoint' | 'fan' | 'release';
const ACTION_NAME: Record<Action, string> = { start: 'Start', step: 'Step', stop: 'Stop', setpoint: 'Setpoint', fan: 'Fan', release: 'Release' };

const saved = (key: string) => {
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
};
const at = () => new Date().toLocaleTimeString();
const round3 = (x: number) => Math.round(x * 1000) / 1000;

function backendFromMeta(): 'flask' | 'nf' {
  const m = document.querySelector('meta[name="twin-backend"]')?.getAttribute('content');
  if (m === 'flask' || m === 'nf') return m;
  const p = window.location.pathname;
  return p.includes('energyplus-twin') || p.includes('boptest-twin') || window.location.port === '8090' ? 'nf' : 'flask';
}

function benchConfig() {
  const params = new URLSearchParams(location.search);
  const cfg = (window as unknown as { TWIN_BENCH?: { name?: string; unit?: string; layer?: string } }).TWIN_BENCH || {};
  const name = params.get('bench') || cfg.name || '';
  return {
    name,
    unit: (params.get('bench_unit') || cfg.unit || '').toUpperCase() as 'C' | 'F' | '',
    layer: params.get('bench_layer') || cfg.layer || BENCH_LAYER_DEFAULT,
  };
}

export default function App() {
  const backend = backendFromMeta();
  const benchCfg = benchConfig();
  const [geo, setGeo] = useState<GeometryJson | null>(null);
  const [ep, setEp] = useState<EpResults | null>(null);
  const [signals, setSignals] = useState<TwinSignals>(emptySignals());
  const [mode, setMode] = useState<Mode>('cdl');
  const [sp, setSp] = useState<Setpoints>({ heat: 20, cool: 22 });
  const [single, setSingle] = useState(saved('twin_sp_mode') !== 'separate');
  const [activeCool, setActiveCool] = useState(24);
  const touched = useRef(false);
  const [fresh, setFresh] = useState<{ seq: number; heat: boolean; cool: boolean; cdl: boolean } | null>(null);
  const [notice, setNotice] = useState<{ text: string; error: boolean } | null>(null);
  const [action, setAction] = useState<Action | null>(null);
  const [info, setInfoState] = useState<SessionInfo | null>(null);
  const infoRef = useRef<SessionInfo | null>(null);
  const setInfo = (next: SessionInfo | null) => {
    infoRef.current = next;
    setInfoState(next);
  };
  /** The session on screen can not go on: it was closed, lost with a hook restart, or failed. */
  const [dead, setDead] = useState(false);
  const [offline, setOffline] = useState<string | null>(null);
  const [waiting, setWaiting] = useState(false);
  const [booting, setBooting] = useState(false); // Flask only: it answers before BOPTEST is ready
  const [duration, setDuration] = useState<Duration>(() => {
    const d = saved('twin_duration');
    return d === 'continuous' ? d : d === '1' ? 1 : 24;
  });
  const [stepS, setStepS] = useState(() => (['60', '300', '900'].includes(saved('twin_step_s') || '') ? Number(saved('twin_step_s')) : 300));
  const [msPerUpdate, setMsPerUpdate] = useState<number | null>(null);
  const [fanPending, setFanPending] = useState(false);
  const [url, setUrl] = useState(() => new URLSearchParams(location.search).get('boptest') || saved('boptest_url') || '');
  const [reach, setReach] = useState<Reach>('unknown');
  const [bindings, setBindings] = useState<PointBinding[] | null>(null);
  useEffect(() => void loadConfig().then((c) => setBindings(c.bindings)), []);
  const [relayState, setRelayState] = useState<RelayState>({ armed: false, release: '', relays: [], message: '', error: false });
  const relay = useMemo(() => {
    const wanted = relayConfig(location.search);
    for (const [role, id] of [['heat', 'heat_call'], ['cool', 'cool_call']] as const) { // an address is no approval: that comes from the file on the device
      const reviewed = bindings?.find((b) => b.id === id && b.real_point === wanted[role]?.point);
      if (wanted[role] && reviewed?.pin) wanted[role]!.pin = reviewed.pin;
    }
    return bindings && backend === 'nf' && (wanted.heat || wanted.cool) ? new RelayController(wanted, setRelayState) : null;
  }, [backend, bindings]);
  const [resets, setResets] = useState(0);
  const [playing, setPlaying] = useState(false);
  const { mode: unit } = useUnits();
  const [focus, setFocus] = useState<'overview' | 'thermostat'>('overview');
  const [binding, setBinding] = useState(loadBinding());
  const [benchC, setBenchC] = useState<number | null>(null);
  const [benchUuid, setBenchUuid] = useState<string | null>(null);
  const [benchHist, setBenchHist] = useState<HistoryPoint[]>([]);
  const [benchUnit, setBenchUnit] = useState<'C' | 'F'>('C');
  const [simTrace, setSimTrace] = useState<SimPoint[]>([]);
  const owner = useMemo(() => localStorage.getItem('twin_owner') || `web-${Math.random().toString(36).slice(2, 10)}`, []);

  useEffect(() => {
    if ((window as unknown as { __TWIN_TEST__?: boolean }).__TWIN_TEST__) {
      (window as unknown as { __twinFocus?: string }).__twinFocus = focus;
    }
  }, [focus]);

  useEffect(() => {
    localStorage.setItem('twin_owner', owner);
    Promise.all([loadGeometry('./streaming/'), loadEpResults('./streaming/')]).then(([g, e]) => {
      setGeo(g);
      setEp(e);
    });
  }, []);

  const misses = useRef(0);
  const poll = useCallback(async () => {
    try {
      if (backend === 'flask') {
        const seen = await flaskLivePoll();
        setSignals(seen.signals);
        setInfo(seen.info);
        setPlaying(seen.status === 'running');
        setBooting(seen.status === 'starting');
        if (seen.status === 'failed' && seen.error) setNotice({ text: friendlyError(seen.error), error: true });
        misses.current = 0;
        setOffline(null);
        return;
      }
      const pts = await readAllPoints();
      const selected = selectPoints(pts, binding);
      setSignals((last) => viewFromSelected(selected, last));
      misses.current = 0;
      setOffline(null);
    } catch (e) {
      // One lost poll is not a lost session: a relay must not chatter with the Wi-Fi. Three in a row are.
      misses.current += 1;
      if (misses.current >= 3) {
        setSignals(emptySignals('unavailable'));
        setOffline(friendlyError(errorText(e)));
      }
    }
  }, [backend, binding]);

  useEffect(() => {
    poll();
    const id = setInterval(poll, 3000);
    return () => clearInterval(id);
  }, [poll]);

  const appendSim = useCallback((zoneC: number | null) => {
    if (zoneC === null || !Number.isFinite(zoneC)) return;
    setSimTrace((prev) => [...prev.slice(-200), { t: Date.now(), c: zoneC }]);
  }, []);

  useEffect(() => {
    appendSim(signals.zoneC);
  }, [signals.zoneC, signals.status, appendSim]);

  const refreshBench = useCallback(async () => {
    if (!benchCfg.name || backend !== 'nf') {
      setBenchC(null);
      return;
    }
    const pt = await findBenchPoint(benchCfg.name, benchCfg.layer);
    if (!pt) {
      setBenchC(null);
      return;
    }
    setBenchUuid(pt.uuid);
    const lv = pt.latestValue || {};
    const raw = ['double', 'real', 'int', 'value'].map((k) => lv[k]).find((x) => x !== undefined && x !== null);
    const val = Number(raw);
    if (!Number.isFinite(val)) {
      setBenchC(null);
      return;
    }
    const { unit: u } = Units.temperatureUnit({ device: pt.units, binding: benchCfg.unit });
    if (!u) {
      setBenchC(null);
      return;
    }
    setBenchUnit(u);
    setBenchC(cFromRaw(val, u));
  }, [benchCfg, backend]);

  useEffect(() => {
    refreshBench();
    const id = setInterval(refreshBench, 10000);
    return () => clearInterval(id);
  }, [refreshBench]);

  const loadBenchHistory = useCallback(async () => {
    if (!benchUuid || backend !== 'nf') return;
    const to = new Date();
    const from = new Date(to.getTime() - 7 * 86400000);
    const hist = await fetchPointHistory(benchUuid, from.toISOString(), to.toISOString(), benchUnit);
    setBenchHist(hist);
  }, [benchUuid, backend, benchUnit]);

  useEffect(() => {
    loadBenchHistory();
    const id = setInterval(loadBenchHistory, 60000);
    return () => clearInterval(id);
  }, [loadBenchHistory]);

  // One hook action at a time: Normal Framework refuses a second one, so a setpoint waits for the step in flight.
  const sent = useRef('');
  const queue = useRef<Promise<unknown>>(Promise.resolve());
  const inTurn = <T,>(job: () => Promise<T>): Promise<T> => {
    const next = queue.current.then(job, job);
    queue.current = next.catch(() => undefined);
    return next;
  };

  /** Run one session action. It says what was accepted, or in plain words what went wrong. */
  const attempt = async (name: Action, job: () => Promise<string | void>): Promise<boolean> => {
    try {
      const said = await inTurn(async () => {
        setAction(name);
        if (name !== 'step') setNotice(null);
        return job();
      });
      if (said) setNotice({ text: said, error: false });
      else if (name === 'step') setNotice((n) => (n?.error ? null : n));
      return true;
    } catch (e) {
      const raw = errorText(e);
      // A failed start leaves no session either, unless it was refused before it touched the running one.
      if (isDead(raw) || (name === 'start' && !/another owner|address first|case profile/.test(raw))) setDead(true);
      setNotice({ text: `${ACTION_NAME[name]} failed: ${friendlyError(raw, cleanUrl(url))}`.slice(0, 320), error: true });
      return false;
    } finally {
      await poll();
      setAction((now) => (now === name ? null : now)); // a queued action may already have begun
      setWaiting(false);
    }
  };

  const absorb = (r: HookResult | undefined) => {
    if (!r) return;
    if (typeof r.cool_sp_c === 'number') setActiveCool(r.cool_sp_c);
    if (r.start_time_s !== undefined) {
      setInfo({ startS: r.start_time_s, simS: r.sim_time_s ?? null, stepS: r.step_s ?? 900, steps: r.steps ?? 0, fan: r.fan ?? null });
    }
    if (r.points) {
      setFresh({
        seq: Number(r.sample_id),
        heat: r.points.bop_next_heating === 1,
        cool: r.points.bop_next_cooling === 1,
        cdl: r.points.bop_mode === 1,
      });
    }
  };

  const nfAction = async (args: Record<string, string | boolean | number>) => {
    const out = await runHookOnce({ ...args, owner }, () => setWaiting(true));
    if (!out.ok) throw new Error(errorText(out.error || out.result));
    saveBindingFromResult(out.result);
    setBinding(loadBinding());
    absorb(out.result as HookResult | undefined);
  };

  const onStart = async () => {
    setPlaying(false);
    await attempt('start', async () => {
      const fresh = () => {
        setDead(false);
        setFanPending(false);
        setMsPerUpdate(null);
        setSimTrace([]);
        sent.current = '';
      };
      if (backend === 'flask') {
        await flaskStart(mode, sp.heat, stepS);
        fresh();
        return;
      }
      const server = cleanUrl(url);
      if (!server) throw new Error('enter the BOPTEST server address first');
      localStorage.setItem('boptest_url', server);
      const args = { action: 'start', boptest_url: server, mode, step_s: stepS, heat_sp_c: round3(sp.heat), cool_sp_c: round3(sp.cool) };
      try {
        await nfAction(args);
      } catch (e) {
        if (!/another owner/.test(String(e)) || !confirm('Another browser owns the BOPTEST session. Stop it and start yours?')) throw e;
        await nfAction({ ...args, takeover: true });
      }
      fresh();
      return 'BOPTEST is ready. Press Play to run the house, or Step to go one step at a time.';
    });
  };

  const onStep = async (steps = 1) => {
    const from = performance.now();
    const ok = await attempt('step', async () => {
      if (backend === 'flask') await flaskCommand({ action: 'step' });
      else await nfAction({ action: 'step', steps });
      setFanPending(false);
    });
    if (ok && steps > 1) setMsPerUpdate((ms) => (ms === null ? performance.now() - from : 0.7 * ms + 0.3 * (performance.now() - from)));
    if (ok && steps === 1) setMsPerUpdate((ms) => ms ?? performance.now() - from);
    return ok;
  };

  const onPlayToggle = async () => {
    setNotice(null);
    if (backend === 'nf') return setPlaying((p) => !p);
    // Flask advances the simulation itself; the button only tells it to go on or to wait.
    await flaskCommand({ action: playing ? 'pause' : 'resume' }).catch((e) => setNotice({ text: friendlyError(errorText(e)), error: true }));
    await poll();
  };

  const onStop = async () => {
    setPlaying(false);
    void relay?.release('Simulation stopped: relays released and disarmed.');
    await attempt('stop', async () => {
      if (backend === 'flask') await flaskCommand({ action: 'stop' });
      else await nfAction({ action: 'stop' });
      return 'Simulation stopped. BOPTEST is free for the next run.';
    });
  };

  const onRelease = () =>
    attempt('release', async () => {
      await nfAction({ action: 'release' });
      return `Setpoint released, accepted ${at()}. The BOPTEST schedule takes over at the next step.`;
    });

  const onFan = (command: 'auto' | 'on') =>
    attempt('fan', async () => {
      await nfAction({ action: 'fan', fan: command });
      setFanPending(true);
      return `Fan ${command} sent, accepted ${at()}.${playing ? '' : ' Press Play or Step to apply it.'}`;
    });

  const active = !dead && (signals.status === 'running' || signals.status === 'paused');
  const spKey = `${round3(sp.heat)}/${round3(sp.cool)}`;
  const activeKey = `${signals.setpointC === null ? '' : round3(signals.setpointC)}/${round3(backend === 'nf' ? activeCool : sp.cool)}`;
  const applied = active && spKey === activeKey;

  const onSetpoint = (which: 'heat' | 'cool', c: number) => {
    touched.current = true;
    setSp((now) => moveSetpoint(now, which, c));
  };

  const onZoneSetpoint = (c: number) => {
    touched.current = true;
    if (backend === 'nf') setSp(aroundSetpoint(c, unit));
    else setSp((now) => moveSetpoint(now, 'heat', aroundSetpoint(c, unit).heat));
  };
  const onSingle = (on: boolean) => {
    localStorage.setItem('twin_sp_mode', on ? 'single' : 'separate');
    setSingle(on);
  };

  // A changed setpoint goes to the running session by itself, once the buttons are left alone for a moment.
  useEffect(() => {
    if (!touched.current || !active || applied || sent.current === spKey) return;
    const id = setTimeout(() => {
      sent.current = spKey;
      void attempt('setpoint', async () => {
        if (backend === 'flask') await flaskCommand({ action: 'setpoint', heat_sp_c: round3(sp.heat) });
        else await nfAction({ action: 'setpoint', heat_sp_c: round3(sp.heat), cool_sp_c: round3(sp.cool), mode });
        const cool = backend === 'nf' ? ` / Cool ${formatTemp(sp.cool, unit)}` : '';
        return `Sent Heat ${formatTemp(sp.heat, unit)}${cool}, accepted ${at()}.`;
      }).then((ok) => {
        if (!ok) sent.current = '';
      });
    }, 700);
    return () => clearTimeout(id);
  }, [spKey, active, applied]); // eslint-disable-line react-hooks/exhaustive-deps

  // Opened while a session runs: show its setpoints, not the defaults.
  useEffect(() => {
    if (!active || action === 'start' || touched.current || signals.setpointC === null) return;
    const heat = signals.setpointC;
    setSp((now) => (now.heat === heat ? now : { heat, cool: Math.max(now.cool, heat + 1) }));
  }, [active, signals.setpointC]);
  const asked = useRef(false);
  useEffect(() => {
    if (backend !== 'nf' || !active || asked.current) return;
    asked.current = true;
    if (infoRef.current) return; // started from this page
    void inTurn(async () => {
      const seen = await runHookOnce({ action: 'status' });
      const r = seen.ok ? (seen.result as HookResult | undefined) : undefined;
      if (!r) return;
      absorb(r);
      if (r.testid === null) setDead(true); // the points outlived the session, for example after a hook restart
      const cool = r.cool_sp_c;
      if (typeof cool !== 'number') return;
      if (!touched.current) setSp((now) => moveSetpoint(now, 'cool', cool));
    });
  }, [active]); // eslint-disable-line react-hooks/exhaustive-deps

  // The hook's answer carries the decision at the new setpoints; the stored points get it with the next sample.
  const decided = fresh && fresh.seq === signals.seq ? { callHeat: fresh.heat, callCool: fresh.cool, cdlMode: fresh.cdl } : null;
  const calls = gateCalls({ ...signals, ...decided, status: dead || action === 'start' ? 'stopped' : signals.status });
  // The thermostat keeps showing its last decision while the simulation is paused; the relays do not act on it.
  const shown = gateCalls({ ...signals, ...decided, status: active ? 'running' : signals.status });
  const anyCall = signals.callHeat ?? signals.heatOn;
  const call = !active || anyCall === null ? null : backend === 'flask' ? (signals.heatOn ? 'heat' : 'none') : shown.heat ? 'heat' : shown.cool ? 'cool' : 'none';

  useEffect(() => {
    if (!relay) return;
    void relay.load();
    const off = () => relay.abandon();
    window.addEventListener('pagehide', off);
    return () => {
      window.removeEventListener('pagehide', off);
      relay.abandon();
    };
  }, [relay]);
  const latestCalls = useRef(calls);
  latestCalls.current = calls;
  useEffect(() => {
    if (!relay) return;
    void relay.sync(calls);
    const id = setInterval(() => void relay.sync(latestCalls.current), 5000); // keeps the lease alive
    return () => clearInterval(id);
  }, [relay, calls.heat, calls.cool]); // eslint-disable-line react-hooks/exhaustive-deps

  const runLength = useRef(duration);
  runLength.current = duration;
  useEffect(() => {
    if (!playing || backend !== 'nf') return;
    let cancel = false;
    (async () => {
      while (!cancel) {
        const run = runLength.current;
        const n = batchSteps(infoRef.current?.stepS ?? stepS, run, progressOf(infoRef.current, run).elapsedS);
        if (n === 0) {
          setPlaying(false);
          return;
        }
        if (!(await onStep(n))) {
          setPlaying(false);
          return;
        }
        await new Promise((r) => setTimeout(r, 250));
      }
    })();
    return () => {
      cancel = true;
    };
  }, [playing]); // eslint-disable-line react-hooks/exhaustive-deps

  const progress = progressOf(info, duration);

  // A confirmation is news for a few seconds; an error stays until the next action.
  useEffect(() => {
    if (!notice || notice.error) return;
    const id = setTimeout(() => setNotice(null), 8000);
    return () => clearTimeout(id);
  }, [notice]);
  useEffect(() => {
    if (backend === 'flask' && playing && progress.finished) void onPlayToggle(); // Flask would go on for two weeks
  }, [progress.finished, playing]); // eslint-disable-line react-hooks/exhaustive-deps

  // Can this browser reach the BOPTEST server? The answer itself is not readable from another origin, only that there is one.
  const server = cleanUrl(url);
  const urlProblem = backend === 'flask' ? null : !url.trim() ? 'enter the address' : !server ? 'not an address' : localhostTrap(server, location.hostname) ? 'use the PC address, not localhost' : null;
  useEffect(() => {
    if (backend !== 'nf' || !server || urlProblem) {
      setReach('unknown');
      return;
    }
    let off = false;
    const check = () =>
      fetch(`${server}/version`, { mode: 'no-cors', cache: 'no-store', signal: AbortSignal.timeout(5000) }).then(
        () => !off && setReach('ok'),
        () => !off && setReach('bad'),
      );
    setReach('checking');
    void check();
    const id = setInterval(check, 30000);
    return () => {
      off = true;
      clearInterval(id);
    };
  }, [backend, server, urlProblem]);

  // The panels start below the control bar, which wraps on a narrow screen.
  useEffect(() => {
    const bar = document.getElementById('twin-header');
    if (!bar) return;
    const watch = new ResizeObserver(() => document.documentElement.style.setProperty('--header', `${bar.offsetHeight}px`));
    watch.observe(bar);
    return () => watch.disconnect();
  }, []);

  const phase = phaseOf({
    offline: offline !== null,
    active,
    playing,
    action: booting ? 'start' : action === 'start' || action === 'step' || action === 'stop' ? action : null,
    error: Boolean(notice?.error),
    finished: progress.finished,
  });
  const phaseDetail: Record<Phase, string> = {
    offline: `${offline ?? ''} ${backend === 'nf' ? 'Sign in to Normal Framework in another tab if it asks for a login, then reload.' : 'Is the Flask app running?'}`,
    idle: 'Not started yet. Press Start to launch the live building simulation (about 15 to 30 s).',
    starting: waiting ? 'Waiting for an earlier action to finish on Normal Framework…' : 'BOPTEST is loading the house and warming it up. This takes about 15 to 30 s.',
    ready: 'Ready. Press Play to run the house, or Step to go one step at a time.',
    stepping: 'Working on one step…',
    running: 'Running.',
    finished: `${duration === 'continuous' ? '' : `${duration} h`} finished. Choose a longer run to go on, or Restart for a new one.`,
    stopping: 'Closing the simulation and freeing BOPTEST…',
    error: '',
  };

  const epOverlay = ep !== null && signals.surfByName.size === 0 && signals.status !== 'unavailable';

  return (
  <>
      <ControlBar
        backend={backend}
        mode={mode}
        heatSp={sp.heat}
        coolSp={backend === 'nf' ? sp.cool : null}
        unit={unit}
        applied={applied}
        single={single}
        active={active}
        phase={phase}
        phaseDetail={phaseDetail[phase]}
        notice={action === 'start' || action === 'stop' || phase === 'finished' || phase === 'offline' ? null : notice}
        signals={signals}
        info={info}
        progress={active ? progress : progressOf(null, duration)}
        duration={duration}
        stepS={active ? (info?.stepS ?? stepS) : stepS}
        batch={batchSteps(info?.stepS ?? stepS, duration, 0)}
        msPerUpdate={backend === 'nf' ? msPerUpdate : null}
        url={url}
        urlProblem={urlProblem}
        reach={reach}
        onUrl={(u) => setUrl(cleanUrl(u) ?? u.trim())}
        onDuration={(d) => {
          localStorage.setItem('twin_duration', String(d));
          setDuration(d);
        }}
        onStepS={(s) => {
          localStorage.setItem('twin_step_s', String(s));
          setStepS(s);
        }}
        onMode={setMode}
        onSingle={onSingle}
        onZoneSetpoint={onZoneSetpoint}
        onSetpoint={onSetpoint}
        onStart={onStart}
        onPlayToggle={() => void onPlayToggle()}
        onStep={() => void onStep()}
        onRelease={onRelease}
        onStop={onStop}
        onResetView={() => {
          setFocus('overview');
          setResets((n) => n + 1);
        }}
        onFocusThermostat={() => setFocus('thermostat')}
      />
      <div style={{ position: 'fixed', top: 'var(--header)', left: 0, right: 0, bottom: 24 }}>
        {geo ? (
          <HouseScene
            geometry={geo}
            ep={ep}
            signals={signals}
            unit={unit}
            focus={focus}
            resets={resets}
            epOverlay={epOverlay}
            controls={{
              heatSp: sp.heat,
              coolSp: backend === 'nf' ? sp.cool : null,
              single,
              started: active,
              onZoneSetpoint,
              applied,
              call,
              relay: !relay ? null : !relayState.armed ? 'Relays disarmed' : relayState.relays.some((r) => r.on) ? 'Relay ON' : 'Relay off',
              onSetpoint,
            }}
            onBackgroundClick={() => setFocus('overview')}
            onThermostatClick={() => setFocus('thermostat')}
          />
        ) : (
          <div style={{ padding: 24, color: 'var(--muted)' }}>Loading house…</div>
        )}
      </div>
      <UnitWidget
        active={active}
        call={call}
        hpKw={signals.hpKw}
        fan={info?.fan ?? null}
        fanBusy={action === 'fan'}
        fanPending={fanPending}
        onFan={(c) => void onFan(c)}
      />
      <Legend unit={unit} onToggle={() => setUnits(unit === 'C' ? 'F' : 'C')} />
      {relay && (
        <RelayPanel state={relayState} calls={calls} paused={signals.status === 'paused'} onArm={() => void relay.arm().then(() => relay.sync(latestCalls.current))} onRelease={() => void relay.release()} />
      )}
      <BenchPill
        name={benchCfg.name}
        benchC={benchC}
        twinC={signals.zoneC}
        unit={unit}
        visible={Boolean(benchCfg.name && benchC !== null)}
      />
      <CompareChart
        benchLabel={benchCfg.name || 'bench'}
        benchHistory={benchHist}
        simTrace={simTrace}
        unit={unit}
        visible={backend === 'nf' && Boolean(benchCfg.name)}
      />
      <footer
        style={{
          position: 'fixed',
          bottom: 0,
          left: 0,
          right: 0,
          fontSize: 10,
          color: 'var(--muted)',
          padding: '4px 12px',
          background: 'var(--bar-bg)',
          borderTop: '1px solid var(--line)',
          display: 'flex',
          justifyContent: 'space-between',
        }}
      >
        <span><b>Example drawing: Lesson 1 house.</b> Values come from the BOPTEST test case, not from an EnergyPlus model of this drawing.</span>
        <span>
          Unit drawing adapted from{' '}
          <a href="https://github.com/jscott3201/kelva-bms" style={{ color: 'var(--muted)' }} rel="noreferrer" target="_blank">
            kelva-bms
          </a>{' '}
          by Justin Scott (
          <a href="./licenses/kelva-bms-MIT.txt" style={{ color: 'var(--muted)' }} rel="noreferrer" target="_blank">
            MIT
          </a>
          )
        </span>
      </footer>
    </>
  );
}