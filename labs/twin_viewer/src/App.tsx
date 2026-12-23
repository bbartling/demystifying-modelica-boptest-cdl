import { useCallback, useEffect, useMemo, useState } from 'react';
import { HouseScene } from './components/HouseScene';
import { ControlBar, type Mode } from './components/ControlBar';
import { Legend } from './components/Legend';
import { CompareChart, type SimPoint } from './components/CompareChart';
import { BenchPill } from './components/BenchPill';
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
  const [heatSp, setHeatSp] = useState(21);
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

  const poll = useCallback(async () => {
    try {
      if (backend === 'flask') {
        setSignals(await flaskLivePoll());
        return;
      }
      const pts = await readAllPoints();
      const selected = selectPoints(pts, binding);
      setSignals((last) => viewFromSelected(selected, last));
    } catch {
      setSignals(emptySignals('unavailable'));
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

  const nfAction = async (args: Record<string, string | boolean | number>) => {
    const out = await runHookOnce({ ...args, owner });
    if (out.ok && out.result) saveBindingFromResult(out.result);
    if (out.ok) setBinding(loadBinding());
    await poll();
    return out;
  };

  const onStart = async () => {
    if (backend === 'flask') {
      await flaskStart(mode, heatSp);
    } else {
      const url =
        new URLSearchParams(location.search).get('boptest') ||
        localStorage.getItem('boptest_url') ||
        prompt('BOPTEST URL', 'http://127.0.0.1:5000') ||
        '';
      if (!url) return;
      localStorage.setItem('boptest_url', url);
      await nfAction({ action: 'start', boptest_url: url, mode, heat_sp_c: heatSp });
    }
    setStepCount(0);
    setSimTrace([]);
    await poll();
  };

  const onStep = async () => {
    if (backend === 'flask') await flaskCommand({ action: 'step' });
    else await nfAction({ action: 'step' });
    setStepCount((n) => n + 1);
    await poll();
  };

  const onStop = async () => {
    setPlaying(false);
    if (backend === 'flask') await flaskCommand({ action: 'stop' });
    else await nfAction({ action: 'stop' });
    await poll();
  };

  const onRelease = async () => {
    await nfAction({ action: 'release' });
    await poll();
  };

  const onWriteSp = async () => {
    if (backend === 'flask') await flaskCommand({ action: 'setpoint', heat_sp_c: heatSp });
    else await nfAction({ action: 'setpoint', heat_sp_c: heatSp });
    await poll();
  };

  useEffect(() => {
    if (!playing) return;
    let cancel = false;
    (async () => {
      while (!cancel && playing) {
        await onStep();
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
        heatSp={heatSp}
        playing={playing}
        signals={signals}
        stepCount={stepCount}
        onMode={setMode}
        onHeatSp={setHeatSp}
        onStart={onStart}
        onPlayToggle={() => setPlaying((p) => !p)}
        onStep={onStep}
        onRelease={onRelease}
        onStop={onStop}
        onWriteSp={onWriteSp}
        onResetView={() => setFocus('overview')}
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
            epOverlay={epOverlay}
            onBackgroundClick={() => setFocus('overview')}
            onThermostatClick={() => setFocus('thermostat')}
          />
        ) : (
          <div style={{ padding: 24, color: 'var(--muted)' }}>Loading house…</div>
        )}
      </div>
      <Legend unit={unit} onToggle={() => setUnit((u) => (u === 'C' ? 'F' : 'C'))} />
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