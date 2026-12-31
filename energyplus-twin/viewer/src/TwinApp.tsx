import { lazy, Suspense, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import '@fontsource/outfit/latin-400.css';
import '@fontsource/outfit/latin-600.css';
import '@fontsource/jetbrains-mono/latin-500.css';
import '@fontsource/jetbrains-mono/latin-700.css';
import './twin.css';
import { BuildingView, ModelLine } from './components/BuildingView';
import { ScoreBadge } from './components/ScoreBadge';
import { sameModel, viewOf } from './lib/identity';
import { useIdentity } from './lib/useIdentity';
import { readAddress } from './lib/operator';
import { ProgressBar } from './components/ProgressBar';
import { FlowDiagrams } from './components/hvac/FlowDiagram';
import { SchematicTab } from './components/schematic/SchematicTab';
import { SetpointStepper } from './components/SetpointStepper';
import { RelayArmButton } from './components/RelayArmButton';
import { loadGeometry, type GeometryJson } from './lib/geometry';
import { emptySignals, type TwinSignals } from './lib/liveTypes';
import { type Clock, type Command, type Controller, type Decision, NfController, TWIN_HOST_CONTROLLERS, TwinHostController } from './lib/controllers';
import { gateCalls, holds, RelayController, type RelayState } from './lib/relay';
import { aroundSetpoint, centerOf, moveSetpoint, type Setpoints } from './lib/setpoints';
import { loadConfig, type TwinConfig } from './lib/twinConfig';
import { applyTheme, loadTheme, saveTheme, type ThemeMode } from './lib/theme';
import { isHeld, mayHaveStarted, RunWatch } from './lib/runWatch';
import { isActive, saveToken, tokenOf, TwinServer } from './lib/twinServer';
import { callOf, pinsOf, surfacesOf } from './lib/twinView';
import type { RealValue, Values } from './lib/schematic';
import { formatTemp, type UnitMode } from './lib/units';
import { useRealPoints, useZoneOf } from './lib/useRealPoints';
import { type Contract, type Feature, gateText, missing, NO_CONTRACT, readContract } from './lib/contract';
import { edgeAlive, type EdgeStatus, type Evidence, type RelayEvidence } from './lib/ops';
import { nfNow } from './lib/nfApi';
import { readEdge, readOnly, readOwner } from './lib/opsRead';
import { Closed, Guarded, NextStep, useStaleBuild, WorkspaceHead } from './components/ops/Shell';
import { StatusPanel } from './components/ops/StatusPanel';

const Guideline14 = lazy(() => import('./components/Guideline14'));
const ModelsTab = lazy(() => import('./components/ModelsTab'));
const ForecastTab = lazy(() => import('./components/forecast/Forecast'));
const CompareTab = lazy(() => import('./components/compare/Compare'));
const OperatorTab = lazy(() => import('./components/operator/Operator'));
const HeatTransfer = lazy(() => import('./components/HeatTransfer'));
const HouseScene = lazy(() => import('./components/HouseScene').then((m) => ({ default: m.HouseScene }))); // the drawing is by far the largest part
const Commissioning = lazy(() => import('./components/ops/Commissioning'));

const onNf = document.querySelector('meta[name="twin-backend"]')?.getAttribute('content') === 'nf';
const NO_RELAY: RelayState = { armed: false, release: '', relays: [], message: '', error: false };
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
  const [session, setSession] = useState(0);
  const [tab, setTab] = useState<Tab>(() => (readAddress(location.hash) ? 'operator' : onNf ? 'live' : 'models'));
  useEffect(() => void loadConfig().then(setConfig), []);
  // Another server or another token is another session: everything that was read before is dropped at once.
  return config ? <Twin key={session} config={config} onConfig={(c) => { setConfig(c); setSession((n) => n + 1); }} tab={tab} setTab={setTab} /> : null;
}

type Tab = 'live' | 'schematic' | 'wiring' | 'models' | 'heat' | 'gl14' | 'forecast' | 'compare' | 'operator';
const EDGE_TABS: [Tab, string][] = [['live', 'Digital twin'], ['schematic', 'HVAC schematic'], ['wiring', 'Commissioning']];
const ENGINEERING_TABS: [Tab, string][] = [['models', 'Models & sources'], ['gl14', '365 days · Guideline 14'], ['heat', 'Heat transfer'], ['forecast', 'Forecast'], ['compare', 'Side by side'], ['operator', 'Operator']];
const NEEDS_OF: Partial<Record<Tab, Feature>> = { live: 'live', schematic: 'live', models: 'models', heat: 'heat', gl14: 'gl14', forecast: 'forecast', compare: 'compare', operator: 'operator' };

function Twin({ config, onConfig, tab, setTab: openTab }: { config: TwinConfig; onConfig: (c: TwinConfig) => void; tab: Tab; setTab: (t: Tab) => void }) {
  const [pane, setPane] = useState<'topology' | 'import' | 'history'>('topology');
  const setTab = (next: Tab) => {
    setPane('topology');
    if (next !== 'operator' && location.hash.startsWith('#operator')) history.pushState(null, '', location.pathname + location.search);
    openTab(next);
  };
  useEffect(() => {
    const read = () => { if (readAddress(location.hash)) openTab('operator'); };
    window.addEventListener('popstate', read);
    window.addEventListener('hashchange', read);
    return () => { window.removeEventListener('popstate', read); window.removeEventListener('hashchange', read); };
  }, [openTab]);
  const [unit, setUnit] = useState<UnitMode>('F');
  const [theme, setTheme] = useState<ThemeMode>(() => loadTheme());
  const [geo, setGeo] = useState<GeometryJson | null>(null);
  const [focus, setFocus] = useState<'overview' | 'thermostat'>('overview');
  const [resets, setResets] = useState(0);
  const [spin, setSpin] = useState(false);
  const [clock, setClock] = useState<Clock>('live');
  const [startAt, setStartAt] = useState(config.startAt);
  const [sp, setSp] = useState<Setpoints>(() => aroundSetpoint(((70 - 32) * 5) / 9, 'F'));
  const [separate, setSeparate] = useState(false);
  const [fan, setFan] = useState<'auto' | 'on'>('auto');
  const [decision, setDecision] = useState<Decision>(NONE);
  const [decidedAt, setDecidedAt] = useState(0);
  const [applied, setApplied] = useState('');
  const [busy, setBusy] = useState<'start' | 'stop' | null>(null);
  const [error, setError] = useState('');
  // After a reload the page only watches its run. Nothing is decided or written before somebody presses a button.
  const [controls, setControls] = useState(false);
  const [address, setAddress] = useState(config.twin);
  const [token, setToken] = useState(() => tokenOf(config.twin));
  const [now, setNow] = useState(Date.now());
  const [stepSeconds, setStepSeconds] = useState(60);
  const [outdoorPinLabel, setOutdoorPinLabel] = useState('Outdoor');
  const hostMeta = TWIN_HOST_CONTROLLERS[0];

  const owner = useMemo(() => ownerId(), []);
  const server = useMemo(() => new TwinServer(config.twin, owner), [config.twin, owner]);
  const [, redraw] = useState(0);
  const watch = useMemo(() => new RunWatch(server, sessionStorage, () => redraw((n) => n + 1)), [server]);
  const { run, sample, stepAt } = watch.state;
  const held = isHeld(watch.state);
  const controller = useMemo<Controller>(
    () => (onNf ? new NfController(config.twin, owner) : new TwinHostController(server, hostMeta.id, hostMeta.label, hostMeta.runsOn)),
    [config.twin, server, owner, hostMeta.id, hostMeta.label, hostMeta.runsOn],
  );
  const sampleSeconds = isActive(run) ? (run?.step_seconds ?? 60) : onNf ? 60 : stepSeconds;
  const liveClockLabel = useMemo(() => {
    const s = sampleSeconds;
    if (s >= 3600 && s % 3600 === 0) return `Live ${s / 3600} h`;
    if (s >= 60 && s % 60 === 0) return `Live ${s / 60}-min`;
    return `Live ${s} s`;
  }, [sampleSeconds]);
  const sensors = useMemo(() => (onNf ? config.bindings.filter((b) => !isRelay(b.id)) : []), [config.bindings]);
  const points = useRealPoints(sensors);
  const real = useZoneOf(points.zone_temp);

  const active = isActive(run);
  const runId = active ? run!.run_id : null;
  const { identity, failed: noIdentity } = useIdentity(server, runId);
  const view = viewOf(identity, noIdentity);
  const waiting = view === 'waiting'; // no thermostat decides before the server has said which building the run simulates
  // Values, relays and real sensors belong to the bundled house. With another building, or while it is not known, none of them is used.
  const shownSample = sameModel(run?.model_sha256, identity) ? sample : null;
  const houseSample = view === 'house' ? shownSample : null;
  const command = useMemo<Command | null>(() => (view === 'equipment' || view === 'waiting' ? null : { sp, fan }), [sp, fan, view]);
  const latest = useRef(command);
  latest.current = command;
  const key = JSON.stringify(command);

  useEffect(() => void loadGeometry().then(setGeo).catch((e) => setError(String(e))), []);
  useEffect(() => {
    if (!config.twin) return;
    void server.health().then((h) => {
      const loc = h.weather?.location?.trim();
      if (loc) setOutdoorPinLabel(`Outdoor - ${loc}`);
      const step = (h as { defaults?: { step_seconds?: number } }).defaults?.step_seconds;
      if (step && step >= 60) setStepSeconds(step);
    }).catch(() => undefined);
  }, [server, config.twin]);
  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), 5000);
    return () => clearInterval(id);
  }, []);

  // A reload finds its own run again. Values come straight from the twin server, whoever runs the thermostat.
  useEffect(() => {
    watch.restore();
    if (isHeld(watch.state)) setClock(watch.state.clock);
    return () => watch.close();
  }, [watch]);
  const readFails = watch.state.failed === 3 ? watch.state.error : '';
  useEffect(() => { if (readFails) setError(readFails); }, [readFails]);

  // What the twin server can do, whether it answers, and what this caller may do there. An old server has fewer calls than this page knows.
  const [contract, setContract] = useState<Contract>(NO_CONTRACT);
  const [may, setMay] = useState<{ role: string | null; may: string[] } | null>(null);
  const [silentSince, setSilentSince] = useState<number | null>(null);
  useEffect(() => {
    if (onNf && !config.twin) return;
    let off = false;
    let timer = 0;
    let known = false;
    const look = async () => {
      try {
        await server.health();
        if (off) return;
        setSilentSince(null);
        if (!known) {
          const c = await readContract(server);
          if (off) return;
          known = c.state === 'known';
          setContract(c);
          if (c.paths.has('/api/whoami')) await server.request<{ role: string | null; may: string[] }>('/api/whoami').then((w) => { if (!off) setMay(w); }).catch(() => undefined);
        }
      } catch (e) {
        if (off) return;
        known = false; // it may come back as another version
        setSilentSince((t) => t ?? Date.now());
        setContract({ ...NO_CONTRACT, state: 'silent', error: (e as Error).message });
      }
      if (!off) timer = window.setTimeout(look, 15000);
    };
    void look();
    return () => { off = true; clearTimeout(timer); };
  }, [server, config.twin]);
  const stale = useStaleBuild();

  // What the edge service stored and who holds the outputs. Reads only, and only on the device.
  const [edge, setEdge] = useState<{ status: EdgeStatus | null; error: string; owner: Evidence['owner']; at: number | null }>({ status: null, error: '', owner: null, at: null });
  useEffect(() => {
    if (!onNf) return;
    let off = false;
    let timer = 0;
    const get = readOnly();
    const look = async () => {
      const [status, owner] = await Promise.all([readEdge(get).catch((e: Error) => e), readOwner(get).catch(() => null)]);
      if (off) return;
      const at = Date.now();
      setEdge((old) => (status instanceof Error ? { status: null, error: status.message, owner, at: owner ? at : old.at } : { status, error: '', owner, at }));
      timer = window.setTimeout(look, 20000);
    };
    void look();
    return () => { off = true; clearTimeout(timer); };
  }, []);

  const [relays, setRelays] = useState<RelayState>(NO_RELAY);
  const relay = useMemo(() => {
    const pin = (id: string, point: string) => config.bindings.find((b) => b.id === id && b.real_point === point)?.pin;
    const wanted = { ...(config.heatRelay ? { heat: { point: config.heatRelay, pin: pin('heat_call', config.heatRelay) } } : {}), ...(config.coolRelay ? { cool: { point: config.coolRelay, pin: pin('cool_call', config.coolRelay) } } : {}) };
    return !__TWIN_READ_ONLY__ && onNf && Object.keys(wanted).length ? new RelayController(wanted, setRelays) : null;
  }, [config.heatRelay, config.coolRelay, config.bindings]);
  const fresh = now - decidedAt < 150000;

  useEffect(() => {
    applyTheme(theme);
  }, [theme]);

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
    if (!runId || clock !== 'live' || waiting || !controls) return;
    const tick = () => void decide(() => controller.control(runId, 'live', command), key);
    const soon = setTimeout(tick, 600);
    const id = controller.drivesFastClock ? setInterval(tick, 60000) : 0;
    return () => {
      clearTimeout(soon);
      clearInterval(id);
    };
  }, [runId, clock, key, controller, decide, waiting, controls]); // eslint-disable-line react-hooks/exhaustive-deps

  // Fast clock: batch after batch, each with the newest setpoint. Without a platform the server runs by itself.
  useEffect(() => {
    if (!runId || clock !== 'fast' || !controller.drivesFastClock || waiting || !controls) return;
    let off = false;
    void (async () => {
      for (let lost = 0; !off && lost < 3; ) {
        const c = latest.current;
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
  }, [runId, clock, controller, decide, server, waiting, controls]);
  useEffect(() => {
    if (!runId || clock !== 'fast' || controller.drivesFastClock || waiting) return;
    const id = setTimeout(() => void decide(() => controller.control(runId, 'fast', command), key), 300);
    return () => clearTimeout(id);
  }, [runId, clock, key, controller, decide, waiting]); // eslint-disable-line react-hooks/exhaustive-deps

  const calls = gateCalls({
    status: active && clock === 'live' && fresh && controls && view === 'house' ? 'running' : 'stopped',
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

  useEffect(() => {
    if (view !== 'house' && view !== 'waiting') void relay?.release('Another building: relays released and disarmed.');
  }, [view, relay]);

  const start = async () => {
    if (view === 'waiting') return setError('The server has not said yet which model this is.');
    setBusy('start');
    setError('');
    if (clock === 'fast') await relay?.release('Fast clock: relays released.');
    watch.begin(clock);
    try {
      const d = await controller.start(clock, startAt, command);
      if (!d.runId) throw new Error('the twin server started no run');
      watch.started(d.runId); // stored at once: from here on a slow or failed read loses nothing
      setControls(true);
      setDecision(d);
      setDecidedAt(Date.now());
      setApplied(clock === 'fast' && controller.drivesFastClock ? '' : key);
    } catch (e) {
      if (mayHaveStarted(e)) watch.lost();
      else watch.refused();
      setError(String((e as Error).message));
    }
    setBusy(null);
  };

  // Ends the simulation. The outputs that this page armed are released with it; the edge service and its enable are not touched.
  const stop = async () => {
    setBusy('stop');
    const released = relay?.release('Stopped: relays released and disarmed.');
    try {
      await watch.stop((id) => controller.stop(id));
    } catch (e) {
      setError(String((e as Error).message));
    }
    setDecision((d) => ({ ...d, call: null }));
    await released;
    setBusy(null);
  };

  const call = active ? callOf(decision, houseSample) : null;
  const signals = useMemo<TwinSignals>(() => ({
    ...emptySignals(active ? 'running' : 'idle'),
    zoneC: houseSample?.zone_temp_c ?? null,
    outdoorC: houseSample?.outdoor_temp_c ?? null,
    surfByName: surfacesOf(houseSample),
  }), [houseSample, active]);
  const runCtrl = active && run?.controller ? { label: run.controller.label, runsOn: run.controller.runs_on } : { label: controller.label, runsOn: controller.runsOn };
  const scenePins = useMemo(
    () => view === 'example' ? [] : pinsOf(houseSample, onNf && config.zoneTemp && view === 'house' ? { c: real.c, label: 'Real zone' } : null, outdoorPinLabel),
    [houseSample, view, onNf, config.zoneTemp, real.c, outdoorPinLabel],
  );
  const values = useMemo<Values>(() => ({
    sim: houseSample,
    real: Object.fromEntries([
      ...sensors.map((b): [string, RealValue] => [b.id, points[b.id] ?? { value: null, name: b.real_point, quantity: 'none', error: '' }]),
      ...relays.relays.map((r): [string, RealValue] => [`${r.role}_call`, { value: r.on === null ? null : Number(r.on), name: r.name, quantity: 'none', error: '' }]),
    ]),
    status: { call: call ? CALL[call] : 'Off', setpoint: separate ? `heat ${formatTemp(sp.heat, unit)} · cool ${formatTemp(sp.cool, unit)}` : `set to ${formatTemp(centerOf(sp), unit)}` },
    running: active,
    comparable: active && clock === 'live',
    mode: unit,
  }), [houseSample, sensors, points, relays, call, separate, sp, unit, active, clock]);
  const phase = watch.state.phase;
  const evidence = useMemo<Evidence>(() => {
    const relayEvidence: Evidence['relays'] = {};
    for (const [role, id] of [['heat', 'heat_call'], ['cool', 'cool_call']] as const) {
      const b = config.bindings.find((x) => x.id === id);
      if (!b) continue;
      const seen = relays.relays.find((r) => r.role === role);
      const lost = relays.problems?.[role];
      relayEvidence[role] = { wanted: b.real_point, pin: b.pin, point: seen?.point ?? null, problem: lost?.text ?? (relays.error ? relays.message : ''), code: lost?.code ?? '', read: seen?.readAt ? { array: seen.array ?? [], slot: seen.slot, present: seen.on === null ? null : Number(seen.on), at: seen.readAt } : seen && relays.error ? { problem: relays.message, code: 'communication' } : null } satisfies RelayEvidence;
    }
    const measured = (id: string) => { const p = points[id]; return p ? { name: p.name, value: p.last, at: p.at, error: p.failed ? p.error : '', point: p.point, pin: config.bindings.find((b) => b.id === id)?.pin } : undefined; };
    return {
      now, deviceNow: nfNow(), host: onNf ? 'edge' : 'engineering', edge: edge.status, edgeError: edge.error, owner: edge.owner, relays: relayEvidence,
      feedback: Object.fromEntries((['heat', 'cool'] as const).flatMap((r) => { const m = measured(`${r}_feedback`); return m ? [[r, m]] : []; })),
      page: {
        runId: run?.run_id ?? null, runText: active ? `running, step ${run!.step_index}` : phase === 'pending' ? 'Started, not read yet' : !run ? 'No run. Press Start to simulate' : `The run is over: ${run.finished ? 'finished' : run.status}`, active, clock, controls: controls && controller.drivesFastClock, watching: !controls, house: view === 'house', controller: controller.label,
        requested: sp, applied: applied === key, band: true, simZone: { c: houseSample?.zone_temp_c ?? null, at: stepAt }, stepSeconds: sampleSeconds, decidedAt: decidedAt || null, call: decision.call, error,
        armed: relays.armed, relayMessage: relays.message, relayError: relays.error, leased: { heat: relays.relays.some((r) => r.role === 'heat' && holds(r)), cool: relays.relays.some((r) => r.role === 'cool' && holds(r)) },
        changedAt: Object.fromEntries(relays.relays.map((r) => [r.role, r.changedAt])),
      },
    };
  }, [now, edge, relays, config.bindings, points, run, phase, active, clock, controls, controller, view, sp, applied, key, houseSample, stepAt, sampleSeconds, decidedAt, decision, error]);
  const where = config.twin || (onNf ? 'no server' : 'this computer');
  const edgeRuns = edgeAlive(edge.status, nfNow());
  const mode = !relays.armed && (relays.release === 'pending' || relays.release === 'unknown') ? 'Outputs switched off, release not confirmed' : relays.armed ? `Outputs armed${silentSince ? ', simulation disconnected' : ''}` : silentSince ? 'Disconnected from the simulation' : active ? 'Simulation only' : watch.state.phase === 'starting' || watch.state.phase === 'pending' ? 'Simulation starting' : onNf && edgeRuns ? `Page stopped, edge service in ${edge.status!.mode} mode` : 'Stopped';
  const holder = __TWIN_READ_ONLY__ ? 'none, this package only watches' : relays.relays.some((r) => holds(r)) ? 'this page' : edge.owner?.held ? 'the edge service or another page' : edge.owner ? 'nobody' : 'owner not known';
  const combined = onNf && config.combined;
  const tabs = onNf ? EDGE_TABS : [...ENGINEERING_TABS, ['live', '3D preview'], ['schematic', 'HVAC schematic']] as [Tab, string][];
  const need = NEEDS_OF[tab];
  const closed = tab === 'wiring' || !need ? '' : may && !may.may.includes('read') ? `${where} needs an access token for this. Enter one under ⚙.` : gateText(contract, need, where);
  const { found, failed } = watch.state;
  const field = onNf ? ' This ends the simulation only. The edge service has its own switch.' : '';
  const begun = phase === 'pending' ? <NextStep action={<button type="button" data-testid="run-stop" disabled={busy !== null} onClick={() => void stop()}>Stop this run</button>}><span data-testid="run-pending">Run {watch.state.id!.slice(0, 8)} was started. {watch.state.stopping ? 'It was told to stop, and that is not confirmed yet.' : failed ? `The server did not answer ${failed} ${failed === 1 ? 'question' : 'questions'} about it. It is asked again.` : 'Waiting for its first values.'}{field}</span></NextStep>
    : phase === 'lost' && found?.length ? <NextStep action={<>{found.map((id) => <button key={id} type="button" data-testid="run-found" onClick={() => { watch.follow(id); setError(''); }}>Show run {id.slice(0, 8)}</button>)}</>}>Nothing came back after the start, and {where} has {found.length === 1 ? 'a run' : `${found.length} runs`} of this browser. Show it, then go on or stop it.</NextStep>
    : phase === 'lost' ? <NextStep action={found && <button type="button" data-testid="run-none" onClick={() => { watch.giveUp(); setError(''); }}>It did not start</button>}>Nothing came back after the start. {found ? `${where} has no run of this browser now. A slow start can still appear here.` : `Asking ${where} whether it runs.`}</NextStep>
    : phase === 'gone' ? <NextStep>The server does not know run {watch.state.id!.slice(0, 8)} any more. You can start another one.</NextStep> : null;
  const next = stale ? <NextStep action={<button type="button" onClick={() => location.reload()}>Reload</button>}>{stale}</NextStep>
    : onNf && !config.twin ? <NextStep>No twin server is set. Set its address under ⚙. The wiring check works without it.</NextStep>
      : silentSince && relays.armed ? <NextStep action={<button type="button" data-testid="disarm-silent" onClick={() => void relay?.release('Disarmed: relays released.')}>Disarm outputs</button>}>{where} has not answered since {new Date(silentSince).toLocaleTimeString()}, and this page has its outputs armed. They keep the last call until it is too old, at most 150 s, and then go off.</NextStep>
      : silentSince ? <NextStep>{where} has not answered since {new Date(silentSince).toLocaleTimeString()}. Check that it runs and that its address under ⚙ is right. {onNf ? 'The outputs of the building do not depend on it.' : ''}</NextStep>
        : begun ? begun
        : active && !controls ? <NextStep action={<button type="button" data-testid="resume" onClick={() => setControls(true)}>Resume control</button>}>This page watches a run that it started earlier and decides nothing.</NextStep>
          : contract.state === 'known' && missing(contract, 'operator').length > 0 ? <NextStep>The twin server is version {contract.version} and older than this page. It does not say which building it simulates, so no value is put on the drawing. Pages it can not serve say so.</NextStep> : null;
  const status = <StatusPanel key={tab} e={evidence} unit={unit} real={points.zone_temp} open={onNf && matchMedia('(min-width: 1000px)').matches} onCheck={onNf ? () => setTab('wiring') : undefined} />;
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
  }, [tab, error, active, clock, separate, onNf]);
  const tabButton = ([id, label]: [Tab, string]) => <button key={id} type="button" role="tab" aria-selected={tab === id} data-testid={`tab-${id}`} onClick={() => setTab(id)}>{label}</button>;

  return (
    <div className="twin" data-tab={tab} ref={twinRef}>
      <header className="bar" ref={barRef}>
        <WorkspaceHead host={onNf ? 'edge' : 'engineering'} mode={mode} owner={holder} simulation={where} answeredAt={server.answeredAt} now={now} link={onNf && config.twin && !combined ? `${config.twin}/viewer/` : null} />
        <div className="tabs" role="tablist">
          {tabs.map(tabButton)}
          {combined && <><span className="ops-group">Engineering, simulation only</span>{ENGINEERING_TABS.map(tabButton)}</>}
        </div>
        {(!onNf || combined) && <a href="?lab=calibration" target="_blank" rel="noopener" style={{ color: 'var(--sim)', fontWeight: 600 }}>Calibration &amp; VAV lab ↗</a>}
        {(tab === 'live' || tab === 'schematic') && (
          <>
            <div className="seg" role="group" aria-label="Clock">
              <button type="button" aria-pressed={clock === 'live'} disabled={held} data-testid="clock-live" title={`${sampleSeconds} simulated seconds per wall-clock ${sampleSeconds} s`} onClick={() => setClock('live')}>{liveClockLabel}</button>
              <button type="button" aria-pressed={clock === 'fast'} disabled={held} data-testid="clock-fast" title="A whole day in a few seconds" onClick={() => setClock('fast')}>Fast 24 h</button>
            </div>
            <select aria-label="Simulated day" data-testid="start-at" value={startAt} disabled={held} onChange={(e) => setStartAt(e.target.value)}>
              {(DAYS.some(([v]) => v === startAt) ? DAYS : [[startAt, startAt], ...DAYS]).map(([v, text]) => <option key={v} value={v}>{text}</option>)}
            </select>
            {held && watch.state.id ? (
              <button type="button" className="stop" data-testid="stop" disabled={busy !== null || watch.state.stopping} onClick={() => void stop()}>{busy === 'stop' || watch.state.stopping ? 'Stopping…' : 'Stop'}</button>
            ) : (
              <button type="button" className="start" data-testid="start" disabled={busy !== null || held || view === 'waiting' || (onNf && !config.twin) || !!closed || (!!may && !may.may.includes('run'))} onClick={() => void start()}>{busy === 'start' ? 'Starting…' : 'Start'}</button>
            )}
            <ProgressBar run={run} />
            {active && sampleSeconds > 60 && <span className="note">Samples every {sampleSeconds} s</span>}
            <span className="note" data-testid="controller-label" title={runCtrl.runsOn}>{runCtrl.label}</span>
          </>
        )}
        <span className="gap" />
        <button type="button" data-testid="theme-toggle" title="Light or dark scene" onClick={() => setTheme((t) => { const next = t === 'dark' ? 'light' : 'dark'; saveTheme(next); return next; })}>
          {theme === 'dark' ? 'Light' : 'Dark'}
        </button>
        {tab !== 'operator' && <button type="button" data-testid="unit-toggle" onClick={() => setUnit((u) => (u === 'C' ? 'F' : 'C'))}>°{unit}</button>}
        <details className="more">
          <summary aria-label="Settings">⚙</summary>
          <form onSubmit={(e) => {
            e.preventDefault();
            const twin = address.trim().replace(/\/+$/, '');
            localStorage.setItem('twin_url', twin);
            saveToken(twin, token.trim());
            onConfig({ ...config, twin });
          }}>
            <label>Twin server
              <input data-testid="twin-url" value={address} disabled={held} placeholder={onNf ? 'http://192.168.1.50:5010' : 'this server'} onChange={(e) => { setAddress(e.target.value); setToken(tokenOf(e.target.value.trim().replace(/\/+$/, ''))); }} />
            </label>
            <label>Access token, only if the server asks for one
              <input data-testid="twin-token" type="password" autoComplete="off" value={token} disabled={held} placeholder="kept in this tab only" onChange={(e) => setToken(e.target.value)} />
            </label>
            <button type="submit" disabled={held}>Use</button>
            <a href={`${config.twin}/docs`} target="_blank" rel="noreferrer">API docs</a>
            <a href="licenses/kelva-bms-MIT.txt" target="_blank" rel="noreferrer">Licence of the unit drawing</a>
          </form>
        </details>
        {next}
      </header>
      {error && <div className="error" role="alert" data-testid="error">{error} <button type="button" aria-label="Close this message" onClick={() => setError('')}>×</button></div>}

      <Guarded key={tab}>
      {!closed && (tab === 'live' || tab === 'schematic') && <ModelLine identity={identity} failed={noIdentity}><ScoreBadge score={identity?.score} />{view === 'example' && <b>Example drawing, not the simulated building</b>}</ModelLine>}
      {tab === 'wiring' ? (
        <Suspense fallback={null}><Commissioning e={evidence} bindings={config.bindings} unit={unit} zone={points.zone_temp}
          links={{ platform: { at: edge.at, error: edge.at === null ? edge.error : '' }, simulator: { at: server.answeredAt, error: config.twin ? (contract.state === 'silent' ? contract.error : '') : 'no address is set', where } }} /></Suspense>
      ) : contract.state === 'waiting' && !(onNf && !config.twin) ? null : closed ? <><Closed text={closed} />{(tab === 'live' || tab === 'schematic') && status}</> : tab === 'heat' ? (
        <Suspense fallback={null}><HeatTransfer server={server} /></Suspense>
      ) : tab === 'forecast' ? (
        <Suspense fallback={null}><ForecastTab server={server} /></Suspense>
      ) : tab === 'compare' ? (
        <Suspense fallback={null}><CompareTab server={server} /></Suspense>
      ) : tab === 'operator' ? (
        <Suspense fallback={null}><OperatorTab server={server} onOpen={(page) => { if (page === 'forecast') return setTab('forecast'); setTab('models'); setPane(page); }} /></Suspense>
      ) : tab === 'gl14' ? (
        <Suspense fallback={null}><Guideline14 server={server} contract={contract} where={where} onOperator={() => setTab('operator')} /></Suspense>
      ) : tab === 'models' ? (
        <Suspense fallback={null}>
          <ModelsTab
            key={pane}
            first={pane}
            server={server}
            activeControllerId={controller.controllerId}
            activeControllerLabel={active && run?.controller ? run.controller.label : controller.label}
          />
        </Suspense>
      ) : view === 'waiting' ? null : view === 'equipment' && identity && tab === 'schematic' ? (
        <main className="models-tab under-line"><FlowDiagrams server={server} version={run ? `run:${run.run_id}` : 'active'} sample={shownSample} from={run ? `run ${run.run_id.slice(0, 8)}, simulated` : ''} /></main>
      ) : view === 'equipment' && identity ? (
        <BuildingView key={server.url} server={server} identity={identity} run={run} sample={shownSample} onEquipment={() => setTab('models')} />
      ) : tab === 'schematic' ? (
        <>
          <SchematicTab values={values}>
            {separate ? (
              <>
                <SetpointStepper id="plant-heat-sp" label="Heat to" color="#ff8a4c" unit={unit} valueC={sp.heat} onChange={(c) => onSide('heat', c)} />
                <SetpointStepper id="plant-cool-sp" label="Cool to" color="#5bd0ff" unit={unit} valueC={sp.cool} onChange={(c) => onSide('cool', c)} />
              </>
            ) : (
              <SetpointStepper id="plant-zone-sp" label="Set to" color="#3dba9d" unit={unit} valueC={centerOf(sp)} onChange={onZone} />
            )}
            <div className="seg" role="group" aria-label="Fan">
              {(['auto', 'on'] as const).map((f) => <button key={f} type="button" data-testid={`plant-fan-${f}`} aria-pressed={fan === f} onClick={() => setFan(f)}>Fan {f}</button>)}
            </div>
            <span className="note">{!active ? '' : !controls ? 'Watching, not sent' : applied === key ? 'In use' : 'Sending…'}</span>
            <button type="button" data-testid="sp-mode" aria-pressed={separate} onClick={() => setSeparate((s) => !s)}>{separate ? 'Separate heat/cool' : 'Single setpoint'}</button>
            {!__TWIN_READ_ONLY__ && relay && view === 'house' && (
              <RelayArmButton state={relays} clock={clock}
                onArm={() => void relay.arm().then(() => relay.sync(latestCalls.current))} onRelease={() => void relay.release()} />
            )}
          </SchematicTab>
          {status}
          <footer className="legend" data-testid="legend">
            <span className="sim"><i />EnergyPlus Digital Twin</span>{view === 'example' && <span>Example drawing</span>}
            {onNf && config.bindings.length > 0 && <span className="real"><i />Real BACnet</span>}
          </footer>
        </>
      ) : (
        <>
          <main className="stage stage--solo" data-testid="stage">
            {geo && (
              <Suspense fallback={null}><HouseScene
                geometry={geo} ep={null} signals={signals} unit={unit} focus={focus} resets={resets} epOverlay={false} pins={scenePins} spin={spin} theme={theme}
                controls={{ heatSp: sp.heat, coolSp: sp.cool, single: !separate, started: active, onZoneSetpoint: onZone, applied: active && applied === key, call, relay: null, onSetpoint: onSide, realC: onNf && config.zoneTemp && view === 'house' ? real.c : undefined }}
                onBackgroundClick={() => setFocus('overview')}
                onThermostatClick={() => setFocus('thermostat')}
              /></Suspense>
            )}
          </main>
          {status}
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
      </Guarded>
    </div>
  );
}
