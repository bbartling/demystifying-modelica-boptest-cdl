import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { HouseScene } from './components/HouseScene';
import { ControlBar, type Mode } from './components/ControlBar';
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
import { cFromRaw, isFahrenheitUnits, type UnitMode } from './lib/units';
import { moveSetpoint, type Setpoints } from './lib/setpoints';
import { gateCalls, relayConfig, RelayController, type RelayState } from './lib/relay';

type HookResult = { sample_id?: number; cool_sp_c?: number; points?: Record<string, number | null> };
const round3 = (x: number) => Math.round(x * 1000) / 1000;

function backendFromMeta(): 'flask' | 'nf' {
  const m = document.querySelector('meta[name="twin-backend"]')?.getAttribute('content');
  if (m === 'flask' || m === 'nf') return m;
  return window.location.pathname.includes('boptest-twin') || window.location.port === '8090' ? 'nf' : 'flask';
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
  const [sp, setSp] = useState<Setpoints>({ heat: 21, cool: 24 });
  const [activeCool, setActiveCool] = useState(24);
  const touched = useRef(false);
  const [fresh, setFresh] = useState<{ seq: number; heat: boolean; cool: boolean; cdl: boolean } | null>(null);
  const [notice, setNotice] = useState<{ text: string; error: boolean } | null>(null);
  const [busy, setBusy] = useState(false);
  const [relayState, setRelayState] = useState<RelayState>({ armed: false, relays: [], message: '', error: false });
  const relay = useMemo(() => {
    const wanted = relayConfig(location.search);
    return backend === 'nf' && (wanted.heat || wanted.cool) ? new RelayController(wanted, setRelayState) : null;
  }, [backend]);
  const [resets, setResets] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [stepCount, setStepCount] = useState(0);
  const [unit, setUnit] = useState<UnitMode>('C');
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
        setSignals(await flaskLivePoll());
        misses.current = 0;
        return;
      }
      const pts = await readAllPoints();
      const selected = selectPoints(pts, binding);
      setSignals((last) => viewFromSelected(selected, last));
      misses.current = 0;
    } catch {
      // One lost poll is not a lost session: a relay must not chatter with the Wi-Fi. Three in a row are.
      misses.current += 1;
      if (misses.current >= 3) setSignals(emptySignals('unavailable'));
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
    const u = (benchCfg.unit || (isFahrenheitUnits(pt.units) ? 'F' : 'C')) as 'C' | 'F';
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
  const queue = useRef<Promise<unknown>>(Promise.resolve());
  const inTurn = <T,>(job: () => Promise<T>): Promise<T> => {
    const next = queue.current.then(job, job);
    queue.current = next.catch(() => undefined);
    return next;
  };

  /** Run one session action and show its failure instead of hiding it. */
  const attempt = async (label: string, job: () => Promise<void>): Promise<boolean> => {
    if (label !== 'Stepping') setNotice({ text: `${label}…`, error: false }); // steps repeat every few seconds
    try {
      await inTurn(job);
      setNotice(null);
      return true;
    } catch (e) {
      setNotice({ text: `${label} failed: ${e instanceof Error ? e.message : e}`.slice(0, 180), error: true });
      return false;
    } finally {
      await poll();
    }
  };

  const nfAction = async (args: Record<string, string | boolean | number>) => {
    const out = await runHookOnce({ ...args, owner });
    if (!out.ok) throw new Error(String(out.error || out.result || 'no answer'));
    saveBindingFromResult(out.result);
    setBinding(loadBinding());
    const r = out.result as HookResult | undefined;
    if (typeof r?.cool_sp_c === 'number') setActiveCool(r.cool_sp_c);
    if (r?.points) {
      setFresh({
        seq: Number(r.sample_id),
        heat: r.points.bop_next_heating === 1,
        cool: r.points.bop_next_cooling === 1,
        cdl: r.points.bop_mode === 1,
      });
    }
  };

  const onStart = async () => {
    setBusy(true);
    await attempt('Starting', async () => {
      if (backend === 'flask') {
        await flaskStart(mode, sp.heat);
        return;
      }
      const url =
        new URLSearchParams(location.search).get('boptest') ||
        localStorage.getItem('boptest_url') ||
        prompt('BOPTEST URL', 'http://127.0.0.1:5000') ||
        '';
      if (!url) return;
      localStorage.setItem('boptest_url', url);
      const args = { action: 'start', boptest_url: url, mode, heat_sp_c: round3(sp.heat), cool_sp_c: round3(sp.cool) };
      try {
        await nfAction(args);
      } catch (e) {
        if (!/another owner/.test(String(e)) || !confirm('Another browser owns the BOPTEST session. Stop it and start yours?')) throw e;
        await nfAction({ ...args, takeover: true });
      }
    });
    setBusy(false);
    setStepCount(0);
    setSimTrace([]);
  };

  const onStep = async () => {
    const ok = await attempt('Stepping', async () => {
      if (backend === 'flask') await flaskCommand({ action: 'step' });
      else await nfAction({ action: 'step' });
    });
    if (ok) setStepCount((n) => n + 1);
    return ok;
  };

  const onStop = async () => {
    setPlaying(false);
    void relay?.release('Simulation stopped: relays released and disarmed.');
    await attempt('Stopping', async () => {
      if (backend === 'flask') await flaskCommand({ action: 'stop' });
      else await nfAction({ action: 'stop' });
    });
  };

  const onRelease = () => attempt('Releasing setpoint', () => nfAction({ action: 'release' }));

  const active = signals.status === 'running' || signals.status === 'paused';
  const spKey = `${round3(sp.heat)}/${round3(sp.cool)}`;
  const activeKey = `${signals.setpointC === null ? '' : round3(signals.setpointC)}/${round3(backend === 'nf' ? activeCool : sp.cool)}`;
  const applied = active && spKey === activeKey;

  const onSetpoint = (which: 'heat' | 'cool', c: number) => {
    touched.current = true;
    setSp((now) => moveSetpoint(now, which, c));
  };

  // A changed setpoint goes to the running session by itself, once the buttons are left alone for a moment.
  const sent = useRef('');
  useEffect(() => {
    if (!touched.current || !active || applied || sent.current === spKey) return;
    const id = setTimeout(() => {
      sent.current = spKey;
      void attempt('Setting setpoint', async () => {
        if (backend === 'flask') await flaskCommand({ action: 'setpoint', heat_sp_c: round3(sp.heat) });
        else await nfAction({ action: 'setpoint', heat_sp_c: round3(sp.heat), cool_sp_c: round3(sp.cool), mode });
      }).then((ok) => {
        if (!ok) sent.current = '';
      });
    }, 700);
    return () => clearTimeout(id);
  }, [spKey, active, applied]); // eslint-disable-line react-hooks/exhaustive-deps

  // Opened while a session runs: show its setpoints, not the defaults.
  useEffect(() => {
    if (!active || touched.current || signals.setpointC === null) return;
    const heat = signals.setpointC;
    setSp((now) => (now.heat === heat ? now : { heat, cool: Math.max(now.cool, heat + 1) }));
  }, [active, signals.setpointC]);
  const asked = useRef(false);
  useEffect(() => {
    if (backend !== 'nf' || !active || asked.current) return;
    asked.current = true;
    if (touched.current) return;
    void inTurn(async () => {
      const cool = ((await runHookOnce({ action: 'status' })).result as HookResult | undefined)?.cool_sp_c;
      if (typeof cool !== 'number') return;
      setActiveCool(cool);
      if (!touched.current) setSp((now) => moveSetpoint(now, 'cool', cool));
    });
  }, [active]); // eslint-disable-line react-hooks/exhaustive-deps

  // The hook's answer carries the decision at the new setpoints; the stored points get it with the next sample.
  const decided = fresh && fresh.seq === signals.seq ? { callHeat: fresh.heat, callCool: fresh.cool, cdlMode: fresh.cdl } : null;
  const calls = gateCalls({ ...signals, ...decided });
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

  useEffect(() => {
    if (!playing) return;
    let cancel = false;
    (async () => {
      while (!cancel) {
        if (!(await onStep())) {
          setPlaying(false);
          return;
        }
        await new Promise((r) => setTimeout(r, 500));
      }
    })();
    return () => {
      cancel = true;
    };
  }, [playing]); // eslint-disable-line react-hooks/exhaustive-deps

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
        busy={busy}
        notice={notice}
        playing={playing}
        signals={signals}
        stepCount={stepCount}
        onMode={setMode}
        onSetpoint={onSetpoint}
        onStart={onStart}
        onPlayToggle={() => setPlaying((p) => !p)}
        onStep={onStep}
        onRelease={onRelease}
        onStop={onStop}
        onResetView={() => {
          setFocus('overview');
          setResets((n) => n + 1);
        }}
        onFocusThermostat={() => setFocus('thermostat')}
      />
      <div style={{ position: 'fixed', top: 44, left: 0, right: 0, bottom: 24 }}>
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
      <Legend unit={unit} onToggle={() => setUnit((u) => (u === 'C' ? 'F' : 'C'))} />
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
          background: 'rgba(15,20,25,.9)',
          borderTop: '1px solid var(--line)',
          display: 'flex',
          justifyContent: 'space-between',
        }}
      >
        <span>Lesson 1 house geometry · BOPTEST twin</span>
        <a href="https://github.com/jscott3201/kelva-bms" style={{ color: 'var(--muted)' }} rel="noreferrer" target="_blank">
          Inspired by kelva-bms
        </a>
      </footer>
    </>
  );
}