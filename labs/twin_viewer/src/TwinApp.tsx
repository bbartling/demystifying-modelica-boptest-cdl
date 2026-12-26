import { lazy, Suspense, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import '@fontsource/outfit/latin-400.css';
import '@fontsource/outfit/latin-600.css';
import '@fontsource/jetbrains-mono/latin-500.css';
import '@fontsource/jetbrains-mono/latin-700.css';
import './twin.css';
import { HouseScene } from './components/HouseScene';
import { ProgressBar } from './components/ProgressBar';
import { SchematicTab } from './components/schematic/SchematicTab';
import { SetpointStepper } from './components/SetpointStepper';
import { RelayArmButton } from './components/RelayArmButton';
import { loadGeometry, type GeometryJson } from './lib/geometry';
import { emptySignals, type TwinSignals } from './lib/liveTypes';
import { type Clock, type Command, type Controller, type Decision, type TwinHostControllerId, NfController, TWIN_HOST_CONTROLLERS, TwinHostController } from './lib/controllers';
import { gateCalls, RelayController, type RelayState } from './lib/relay';
import { aroundSetpoint, centerOf, moveSetpoint, type Setpoints } from './lib/setpoints';
import { pageControlSource, resolveControlPolicy } from './lib/controlPolicy';
import { loadConfig, type TwinConfig } from './lib/twinConfig';
import { isActive, type Run, type Sample, TwinServer } from './lib/twinServer';
import { callOf, pinsOf, surfacesOf } from './lib/twinView';
import type { RealValue, Values } from './lib/schematic';
import { formatTemp, type UnitMode } from './lib/units';
import { useRealPoints, useZoneOf } from './lib/useRealPoints';

const Guideline14 = lazy(() => import('./components/Guideline14'));

const onNf = document.querySelector('meta[name="twin-backend"]')?.getAttribute('content') === 'nf';
const SAVED = 'twin_run';
const NO_RELAY: RelayState = { armed: false, relays: [], message: '', error: false };
const NONE: Decision = { runId: null, call: null, check: null, finished: false, published: null };
const CALL = { heat: 'Heating', cool: 'Cooling', none: 'Satisfied' };
const isRelay = (id: string) => id === 'heat_call' || id === 'cool_call';
const DAYS = [['now', 'Today, now'], ['01-15', 'January 15'], ['04-15', 'April 15'], ['07-15', 'July 15']];

const ownerId = () => {
  const id = localStorage.getItem('twin_owner') || `web-${Math.random().toString(36).slice(2, 10)}`;
  localStorage.setItem('twin_owner', id);
  return id;
};

export default function TwinApp() {
  const [config, setConfig] = useState<TwinConfig | null>(null);
  useEffect(() => void loadConfig().then(setConfig), []);
  return config ? <Twin config={config} onConfig={setConfig} /> : null;
}

function Twin({ config, onConfig }: { config: TwinConfig; onConfig: (c: TwinConfig) => void }) {
  const [tab, setTab] = useState<'live' | 'schematic' | 'gl14'>('live');
  const [unit, setUnit] = useState<UnitMode>('F');
  const [geo, setGeo] = useState<GeometryJson | null>(null);
  const [focus, setFocus] = useState<'overview' | 'thermostat'>('overview');
  const [resets, setResets] = useState(0);
  const [spin, setSpin] = useState(false);
  const [clock, setClock] = useState<Clock>('live');
  const [startAt, setStartAt] = useState(config.startAt);
  const [sp, setSp] = useState<Setpoints>(() => aroundSetpoint(((70 - 32) * 5) / 9, 'F'));
  const [separate, setSeparate] = useState(false);
  const [fan, setFan] = useState<'auto' | 'on'>('auto');
  const [run, setRun] = useState<Run | null>(null);
  const [sample, setSample] = useState<Sample | null>(null);
  const [decision, setDecision] = useState<Decision>(NONE);
  const [decidedAt, setDecidedAt] = useState(0);
  const [applied, setApplied] = useState('');
  const [busy, setBusy] = useState<'start' | 'stop' | null>(null);
  const [error, setError] = useState('');
  const [address, setAddress] = useState(config.twin);
  const [now, setNow] = useState(Date.now());
  const [hostCtrl, setHostCtrl] = useState<TwinHostControllerId>(() => {
    const saved = localStorage.getItem('twin_host_controller');
    return saved === 'cdl_python' ? 'cdl_python' : 'energyplus_builtin';
  });
  const [outdoorPinLabel, setOutdoorPinLabel] = useState('Outdoor');

  const owner = useMemo(() => ownerId(), []);
  const server = useMemo(() => new TwinServer(config.twin, owner), [config.twin, owner]);
  const hostMeta = TWIN_HOST_CONTROLLERS.find((c) => c.id === hostCtrl) ?? TWIN_HOST_CONTROLLERS[0];
  const controller = useMemo<Controller>(
    () => (onNf ? new NfController(config.twin, owner) : new TwinHostController(server, hostMeta.id, hostMeta.label, hostMeta.runsOn)),
    [config.twin, server, owner, hostMeta.id, hostMeta.label, hostMeta.runsOn],
  );
  const sensors = useMemo(() => (onNf ? config.bindings.filter((b) => !isRelay(b.id)) : []), [config.bindings]);
  const points = useRealPoints(sensors);
  const real = useZoneOf(points.zone_temp);

  const active = isActive(run);
  const runId = active ? run!.run_id : null;
  const command = useMemo<Command>(() => ({ sp, fan }), [sp, fan]);
  const latest = useRef({ command, clock });
  latest.current = { command, clock };
  const key = JSON.stringify(command);

  useEffect(() => void loadGeometry().then(setGeo).catch((e) => setError(String(e))), []);
  useEffect(() => {
    if (!config.twin) return;
    void server.health().then((h) => {
      const loc = h.weather?.location?.trim();
      if (loc) setOutdoorPinLabel(`Outdoor - ${loc}`);
    }).catch(() => undefined);
  }, [server, config.twin]);
  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), 5000);
    return () => clearInterval(id);
  }, []);

  // A reload finds its own run again.
  useEffect(() => {
    const saved = JSON.parse(sessionStorage.getItem(SAVED) || 'null') as { url: string; id: string; clock: Clock } | null;
    if (!saved || saved.url !== config.twin) return;
    void server.run(saved.id).then((r) => {
      if (!isActive(r)) return;
      setClock(saved.clock);
      setRun(r);
    }).catch(() => sessionStorage.removeItem(SAVED));
  }, [server, config.twin]);

  // Values come straight from the twin server, whoever runs the thermostat.
  useEffect(() => {
    const id = run?.run_id;
    if (!id) return;
    let off = false;
    let timer = 0;
    let turn = 0;
    let failed = 0;
    const look = async () => {
      try {
        const [r, s] = await Promise.all([server.run(id), server.sample(id)]);
        if (off) return;
        failed = 0;
        setRun(r);
        setSample(s);
        if (turn++ % (latest.current.clock === 'fast' ? 2 : 10) === 0 || r.finished) await server.trace(id);
        if (!isActive(r)) return;
      } catch (e) {
        if (off) return;
        if (++failed === 3) setError(String((e as Error).message));
      }
      if (!off) timer = window.setTimeout(look, failed > 2 ? 5000 : 1000);
    };
    void look();
    return () => {
      off = true;
      clearTimeout(timer);
    };
  }, [run?.run_id, server]);

  const [relays, setRelays] = useState<RelayState>(NO_RELAY);
  const relay = useMemo(() => {
    const wanted = { ...(config.heatRelay ? { heat: config.heatRelay } : {}), ...(config.coolRelay ? { cool: config.coolRelay } : {}) };
    return onNf && Object.keys(wanted).length ? new RelayController(wanted, setRelays) : null;
  }, [config.heatRelay, config.coolRelay]);
  const fresh = now - decidedAt < 150000;
  const controlPolicy = useMemo(
    () => resolveControlPolicy(pageControlSource(onNf, hostCtrl, config.basMirror), run, active && clock === 'live' && !fresh),
    [run, active, clock, fresh, hostCtrl, config.basMirror],
  );
  const mayWrite = controlPolicy.mayWriteInputs;

  const decide = useCallback(async (job: () => Promise<Decision>, used: string) => {
    try {
      const d = await job();
      setDecision(d);
      setDecidedAt(Date.now());
      setApplied(used);
      setError('');
      return true;
    } catch (e) {
      setError(String((e as Error).message));
      return false;
    }
  }, []);

  // Live clock: decide once a minute, and soon after a changed setpoint.
  useEffect(() => {
    if (!runId || clock !== 'live' || !controlPolicy.mayWriteInputs) return;
    const tick = () => void decide(() => controller.control(runId, 'live', command), key);
    const soon = setTimeout(tick, 600);
    const id = controller.drivesFastClock ? setInterval(tick, 60000) : 0;
    return () => {
      clearTimeout(soon);
      clearInterval(id);
    };
  }, [runId, clock, key, controller, decide, controlPolicy.mayWriteInputs]); // eslint-disable-line react-hooks/exhaustive-deps

  // Fast clock: batch after batch, each with the newest setpoint. Without a platform the server runs by itself.
  useEffect(() => {
    if (!runId || clock !== 'fast' || !controller.drivesFastClock) return;
    let off = false;
    void (async () => {
      for (let lost = 0; !off && lost < 3; ) {
        const c = latest.current.command;
        const ok = await decide(() => controller.run(runId, c), JSON.stringify(c));
        lost = ok ? 0 : lost + 1;
        if (!ok) await new Promise((r) => setTimeout(r, 2000));
        const r = await server.run(runId).catch(() => null);
        if (r && !isActive(r)) break;
      }
    })();
    return () => {
      off = true;
    };
  }, [runId, clock, controller, decide, server]);
  useEffect(() => {
    if (!runId || clock !== 'fast' || controller.drivesFastClock) return;
    const id = setTimeout(() => void decide(() => controller.control(runId, 'fast', command), key), 300);
    return () => clearTimeout(id);
  }, [runId, clock, key, controller, decide]); // eslint-disable-line react-hooks/exhaustive-deps

  const calls = gateCalls({
    status: active && clock === 'live' && fresh ? 'running' : 'stopped',
    cdlMode: controller.name === 'CDL',
    callHeat: decision.call?.heating ?? null,
    callCool: decision.call?.cooling ?? null,
  });
  const latestCalls = useRef(calls);
  latestCalls.current = calls;
  useEffect(() => {
    if (!relay) return;
    void relay.load();
    const leave = () => relay.abandon();
    window.addEventListener('pagehide', leave);
    return () => {
      window.removeEventListener('pagehide', leave);
      relay.abandon();
    };
  }, [relay]);
  useEffect(() => {
    if (!relay) return;
    void relay.sync(calls);
    const id = setInterval(() => void relay.sync(latestCalls.current), 5000); // keeps the lease alive
    return () => clearInterval(id);
  }, [relay, calls.heat, calls.cool]); // eslint-disable-line react-hooks/exhaustive-deps

  const start = async () => {
    setBusy('start');
    setError('');
    if (clock === 'fast') await relay?.release('Fast clock: relays released.');
    try {
      const d = await controller.start(clock, startAt, command);
      if (!d.runId) throw new Error('the twin server started no run');
      setSample(null);
      setDecision(d);
      setDecidedAt(Date.now());
      setApplied(clock === 'fast' && controller.drivesFastClock ? '' : key);
      setRun(await server.run(d.runId));
      sessionStorage.setItem(SAVED, JSON.stringify({ url: config.twin, id: d.runId, clock }));
    } catch (e) {
      setError(String((e as Error).message));
    }
    setBusy(null);
  };

  const stop = async () => {
    setBusy('stop');
    const released = relay?.release('Stopped: relays released and disarmed.');
    try {
      await controller.stop(run?.run_id ?? null);
      if (run) setRun(await server.run(run.run_id));
      sessionStorage.removeItem(SAVED);
    } catch (e) {
      setError(String((e as Error).message));
    }
    setDecision((d) => ({ ...d, call: null }));
    await released;
    setBusy(null);
  };

  const call = active ? callOf(decision, sample) : null;
  const signals = useMemo<TwinSignals>(() => ({
    ...emptySignals(active ? 'running' : 'idle'),
    zoneC: sample?.zone_temp_c ?? null,
    outdoorC: sample?.outdoor_temp_c ?? null,
    surfByName: surfacesOf(sample),
  }), [sample, active]);
  const runCtrl = active && run?.controller ? { label: run.controller.label, runsOn: run.controller.runs_on } : { label: controller.label, runsOn: controller.runsOn };
  const scenePins = useMemo(
    () => pinsOf(sample, onNf && config.zoneTemp ? { c: real.c, label: 'Real zone' } : null, outdoorPinLabel),
    [sample, onNf, config.zoneTemp, real.c, outdoorPinLabel],
  );
  const values = useMemo<Values>(() => ({
    sim: sample,
    real: Object.fromEntries([
      ...sensors.map((b): [string, RealValue] => [b.id, points[b.id] ?? { value: null, name: b.real_point, quantity: 'none', error: '' }]),
      ...relays.relays.map((r): [string, RealValue] => [`${r.role}_call`, { value: r.on === null ? null : Number(r.on), name: r.name, quantity: 'none', error: '' }]),
    ]),
    status: { call: call ? CALL[call] : 'Off', setpoint: separate ? `heat ${formatTemp(sp.heat, unit)} · cool ${formatTemp(sp.cool, unit)}` : `set to ${formatTemp(centerOf(sp), unit)}` },
    running: active,
    comparable: active && clock === 'live',
    mode: unit,
  }), [sample, sensors, points, relays, call, separate, sp, unit, active, clock]);
  const onZone = (c: number) => setSp(aroundSetpoint(c, unit));
  const onSide = (which: 'heat' | 'cool', c: number) => setSp((s) => moveSetpoint(s, which, c));

  const twinRef = useRef<HTMLDivElement>(null);
  const barRef = useRef<HTMLElement>(null);
  useLayoutEffect(() => {
    const bar = barRef.current;
    const root = twinRef.current;
    if (!bar || !root) return;
    const sync = () => root.style.setProperty('--twin-bar', `${bar.offsetHeight}px`);
    sync();
    const watch = new ResizeObserver(sync);
    watch.observe(bar);
    return () => watch.disconnect();
  }, [tab, error, active, clock, separate, hostCtrl, onNf]);

  return (
    <div className="twin" data-tab={tab} ref={twinRef}>
      <header className="bar" ref={barRef}>
        <div className="tabs" role="tablist">
          <button type="button" role="tab" aria-selected={tab === 'live'} data-testid="tab-live" onClick={() => setTab('live')}>Digital twin</button>
          <button type="button" role="tab" aria-selected={tab === 'schematic'} data-testid="tab-schematic" onClick={() => setTab('schematic')}>HVAC schematic</button>
          <button type="button" role="tab" aria-selected={tab === 'gl14'} data-testid="tab-gl14" onClick={() => setTab('gl14')}>365 days · Guideline 14</button>
        </div>
        {tab !== 'gl14' && (
          <>
            <div className="seg" role="group" aria-label="Clock">
              <button type="button" aria-pressed={clock === 'live'} disabled={active} data-testid="clock-live" title="One simulated minute per real minute" onClick={() => setClock('live')}>Live 1-min</button>
              <button type="button" aria-pressed={clock === 'fast'} disabled={active} data-testid="clock-fast" title="A whole day in a few seconds" onClick={() => setClock('fast')}>Fast 24 h</button>
            </div>
            <select aria-label="Simulated day" data-testid="start-at" value={startAt} disabled={active} onChange={(e) => setStartAt(e.target.value)}>
              {(DAYS.some(([v]) => v === startAt) ? DAYS : [[startAt, startAt], ...DAYS]).map(([v, text]) => <option key={v} value={v}>{text}</option>)}
            </select>
            {!onNf && (
              <select
                aria-label="Controller"
                data-testid="controller-pick"
                value={hostCtrl}
                disabled={active}
                title={hostMeta.runsOn}
                onChange={(e) => {
                  const id = e.target.value as TwinHostControllerId;
                  setHostCtrl(id);
                  localStorage.setItem('twin_host_controller', id);
                }}
              >
                {TWIN_HOST_CONTROLLERS.map((c) => <option key={c.id} value={c.id}>{c.label}</option>)}
              </select>
            )}
            {active ? (
              <button type="button" className="stop" data-testid="stop" disabled={busy !== null} onClick={() => void stop()}>{busy === 'stop' ? 'Stopping…' : 'Stop'}</button>
            ) : (
              <button type="button" className="start" data-testid="start" disabled={busy !== null || (onNf && !config.twin)} onClick={() => void start()}>{busy === 'start' ? 'Starting…' : 'Start'}</button>
            )}
            <ProgressBar run={run} />
            <span className="note" data-testid="controller-label" title={runCtrl.runsOn}>{runCtrl.label}</span>
            {controlPolicy.lockReason && <span className="note" data-testid="control-lock" title={controlPolicy.lockReason}>Controls locked</span>}
          </>
        )}
        <span className="gap" />
        <button type="button" data-testid="unit-toggle" onClick={() => setUnit((u) => (u === 'C' ? 'F' : 'C'))}>°{unit}</button>
        <details className="more">
          <summary aria-label="Settings">⚙</summary>
          <form onSubmit={(e) => {
            e.preventDefault();
            const twin = address.trim().replace(/\/+$/, '');
            localStorage.setItem('twin_url', twin);
            onConfig({ ...config, twin });
          }}>
            <label>Twin server
              <input data-testid="twin-url" value={address} disabled={active} placeholder={onNf ? 'http://192.168.1.50:5010' : 'this server'} onChange={(e) => setAddress(e.target.value)} />
            </label>
            <button type="submit" disabled={active}>Use</button>
            <a href={`${config.twin}/docs`} target="_blank" rel="noreferrer">API docs</a>
            <a href="licenses/kelva-bms-MIT.txt" target="_blank" rel="noreferrer">Licence of the unit drawing</a>
          </form>
        </details>
      </header>
      {error && <div className="error" role="alert" data-testid="error">{error}</div>}
      {onNf && !config.twin && <div className="error" role="alert">Set the address of the twin server under ⚙.</div>}

      {tab === 'gl14' ? (
        <Suspense fallback={null}><Guideline14 server={server} /></Suspense>
      ) : tab === 'schematic' ? (
        <>
          <SchematicTab values={values}>
            {separate ? (
              <>
                <SetpointStepper id="plant-heat-sp" label="Heat to" color="#ff8a4c" unit={unit} valueC={sp.heat} disabled={active && !mayWrite} onChange={(c) => onSide('heat', c)} />
                <SetpointStepper id="plant-cool-sp" label="Cool to" color="#5bd0ff" unit={unit} valueC={sp.cool} disabled={active && !mayWrite} onChange={(c) => onSide('cool', c)} />
              </>
            ) : (
              <SetpointStepper id="plant-zone-sp" label="Set to" color="#3dba9d" unit={unit} valueC={centerOf(sp)} onChange={onZone} />
            )}
            <div className="seg" role="group" aria-label="Fan">
              {(['auto', 'on'] as const).map((f) => <button key={f} type="button" data-testid={`plant-fan-${f}`} aria-pressed={fan === f} onClick={() => setFan(f)}>Fan {f}</button>)}
            </div>
            <span className="note">{!active ? '' : applied === key ? 'In use' : 'Sending…'}</span>
            <button type="button" data-testid="sp-mode" aria-pressed={separate} onClick={() => setSeparate((s) => !s)}>{separate ? 'Separate heat/cool' : 'Single setpoint'}</button>
            {relay && (
              <RelayArmButton state={relays} clock={clock}
                onArm={() => void relay.arm().then(() => relay.sync(latestCalls.current))} onRelease={() => void relay.release()} />
            )}
          </SchematicTab>
          <footer className="legend" data-testid="legend">
            <span className="sim"><i />EnergyPlus Digital Twin</span>
            {onNf && config.bindings.length > 0 && <span className="real"><i />Real BACnet</span>}
          </footer>
        </>
      ) : (
        <>
          <main className="stage stage--solo" data-testid="stage">
            {geo && (
              <HouseScene
                geometry={geo} ep={null} signals={signals} unit={unit} focus={focus} resets={resets} epOverlay={false} pins={scenePins} spin={spin}
                controls={{ heatSp: sp.heat, coolSp: sp.cool, single: !separate, started: active, onZoneSetpoint: onZone, applied: active && applied === key, call, relay: null, onSetpoint: onSide, realC: onNf && config.zoneTemp ? real.c : undefined }}
                onBackgroundClick={() => setFocus('overview')}
                onThermostatClick={() => setFocus('thermostat')}
              />
            )}
          </main>
          <div className="stage-tools">
            {focus === 'thermostat' ? (
              <button type="button" data-testid="overview" onClick={() => { setSpin(false); setFocus('overview'); setResets((n) => n + 1); }}>Back to house</button>
            ) : (
              <>
                <button type="button" aria-pressed={spin} data-testid="spin" onClick={() => setSpin((s) => !s)}>Orbit</button>
                <button type="button" data-testid="reset-view" onClick={() => { setSpin(false); setFocus('overview'); setResets((n) => n + 1); }}>Reset view</button>
              </>
            )}
          </div>
        </>
      )}
    </div>
  );
}
