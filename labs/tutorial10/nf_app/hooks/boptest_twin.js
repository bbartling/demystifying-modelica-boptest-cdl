// Lesson 10: Normal Framework hook that owns one BOPTEST session and publishes it as NF virtual points.
//
// BOPTEST (IBPSA project1-boptest 0.9.0) runs on the Windows workstation in Docker. This hook runs inside
// Normal Framework (BOSSPI on the bench) and calls the BOPTEST REST API over the LAN, following the client
// contract in normalframework/boptest-sdk (docs/CLIENT_CONTRACT.md): async select, bounded waits, one advance
// at a time, check the returned model time, active zero vs release, stop the session you own.
//
// Trigger on demand:  POST /api/v1/apps/boptest-twin/hooks/boptest-twin   {"action": "step", ...}
// Actions: start | step | pause | resume | release | setpoint | kpi | stop | status
// The session id and controller state live in hook memory (minInstances 1 keeps the instance warm).
'use strict';

const TESTCASE = 'bestest_hydronic_heat_pump';
const STEP_S = 900;
const ZONE_K = 'reaTZon_y';
const BAND_K = 0.5; // CDL Hysteresis uLow/uHigh from labs/tutorial02/models/HeatingThermostat.mo

const session = {
  testid: null, url: null, status: 'idle', mode: 'cdl', period: 'peak_heat_day',
  heatSpC: 21.0, coolSpC: 24.0, setbackC: 16.0, hysHeat: false, hysCool: false,
  heating: false, cooling: false, sample: null, steps: 0, seq: 0, error: null, kpi: null,
  startTime: null, busy: false,
};

const kToC = (k) => k - 273.15;
const cToK = (c) => c + 273.15;
const round = (x, n = 3) => Math.round(x * 10 ** n) / 10 ** n;

function num(args, key, fallback) {
  if (!args || args[key] === undefined || args[key] === '') return fallback;
  const v = Number(args[key]);
  if (!Number.isFinite(v)) throw new Error(`${key} must be a number`);
  return v;
}

// --- BOPTEST REST -------------------------------------------------------------------------------
async function boptest(method, path, body, timeoutMs = 60000) {
  const res = await fetch(session.url + '/' + path, {
    method,
    headers: body === undefined ? { Accept: 'application/json' } : { Accept: 'application/json', 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
    signal: AbortSignal.timeout(timeoutMs),
  });
  const text = await res.text();
  if (!res.ok) throw new Error(`BOPTEST ${method} ${path}: HTTP ${res.status} ${text.slice(0, 200)}`);
  if (path.startsWith('stop/')) return text;
  let json;
  try { json = JSON.parse(text); } catch (e) { throw new Error(`BOPTEST ${method} ${path}: not JSON`); }
  if (json && typeof json === 'object' && 'status' in json && json.status !== 200) {
    throw new Error(`BOPTEST ${method} ${path}: ${json.message || json.status}`);
  }
  return json;
}

async function payload(method, path, body, timeoutMs) {
  const json = await boptest(method, path, body, timeoutMs);
  if (!json || typeof json !== 'object' || !('payload' in json)) throw new Error(`BOPTEST ${method} ${path}: no payload`);
  return json.payload;
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function stopSession() {
  if (!session.testid) return;
  const id = session.testid;
  session.testid = null;
  await boptest('PUT', `stop/${id}`);
}

async function startSession(args) {
  await stopSession().catch(() => {});
  session.url = String(args.boptest_url || session.url || '').replace(/\/+$/, '');
  if (!/^https?:\/\//.test(session.url)) throw new Error('boptest_url is required, e.g. http://192.168.1.50:5000');
  const version = (await payload('GET', 'version')).version;
  if (version !== '0.9.0') throw new Error(`expected BOPTEST 0.9.0, got ${version}`);
  session.mode = String(args.mode || 'cdl');
  session.period = String(args.period || 'peak_heat_day');
  session.heatSpC = num(args, 'heat_sp_c', 21.0);
  session.setbackC = num(args, 'setback_c', 16.0);
  session.hysHeat = false; session.hysCool = false; session.steps = 0; session.kpi = null; session.error = null;
  const selected = await boptest('POST', `testcases/${TESTCASE}/select-async`, undefined, 120000);
  if (!selected || !selected.testid) throw new Error('select-async returned no testid');
  session.testid = String(selected.testid);
  session.sample = null; // a new scenario starts at a different model time
  try {
    const deadline = Date.now() + num(args, 'wait_s', 600) * 1000;
    for (;;) {
      const st = await boptest('GET', `status/${session.testid}`);
      if (String(st).toLowerCase() === 'running') break;
      if (Date.now() > deadline) throw new Error(`session still ${st} after waiting`);
      await sleep(2000);
    }
    await payload('PUT', `scenario/${session.testid}`, { time_period: session.period, electricity_price: 'constant' }, 600000);
    await payload('PUT', `step/${session.testid}`, { step: STEP_S });
    const step = Number(await payload('GET', `step/${session.testid}`));
    if (Math.abs(step - STEP_S) > 1e-6) throw new Error(`step is ${step}, expected ${STEP_S}`);
    session.sample = await advance({});
    session.startTime = session.sample.time;
    session.status = 'running';
  } catch (e) {
    await stopSession().catch(() => {});
    throw e;
  }
}

async function advance(signals) {
  const before = session.sample ? session.sample.time : null;
  const sample = await payload('POST', `advance/${session.testid}`, signals, 300000);
  if (!sample || !Number.isFinite(sample.time)) throw new Error('advance returned no finite model time');
  if (before !== null && Math.abs(sample.time - before - STEP_S) > 1e-6) {
    throw new Error(`model time moved from ${before} to ${sample.time}, expected ${STEP_S} s`);
  }
  if (!Number.isFinite(sample[ZONE_K])) throw new Error('zone temperature missing or non-finite');
  return sample;
}

// --- Lesson 2 CDL thermostat (HeatingThermostat.mo) ---------------------------------------------
function cdlStep(zoneC) {
  const uHeat = session.heatSpC - zoneC;
  if (uHeat > BAND_K) session.hysHeat = true; else if (uHeat < -BAND_K) session.hysHeat = false;
  const uCool = zoneC - session.coolSpC;
  if (uCool > BAND_K) session.hysCool = true; else if (uCool < -BAND_K) session.hysCool = false;
  session.heating = session.hysHeat;
  session.cooling = session.hysCool;
}

function command() {
  if (!session.sample) return {};
  cdlStep(kToC(session.sample[ZONE_K]));
  if (session.mode === 'baseline') return { oveTSet_activate: 0 };
  const target = session.mode === 'setback' ? session.setbackC : (session.heating ? session.heatSpC : session.setbackC);
  return { oveTSet_u: round(cToK(target), 2), oveTSet_activate: 1 };
}

async function stepOnce(n) {
  if (!session.testid) throw new Error('no BOPTEST session; action=start first');
  for (let i = 0; i < n; i++) {
    session.sample = await advance(command());
    session.steps += 1;
  }
  cdlStep(kToC(session.sample[ZONE_K]));
}

// --- NF virtual points -------------------------------------------------------------------------
function pointValues() {
  const s = session.sample || {};
  const has = (k) => Number.isFinite(s[k]);
  return {
    bop_zone_temp_c: has(ZONE_K) ? round(kToC(s[ZONE_K])) : null,
    bop_outdoor_temp_c: has('weaSta_reaWeaTDryBul_y') ? round(kToC(s['weaSta_reaWeaTDryBul_y'])) : null,
    bop_supply_water_c: has('reaTSup_y') ? round(kToC(s['reaTSup_y'])) : null,
    bop_hp_power_w: has('reaPHeaPum_y') ? round(s['reaPHeaPum_y'], 1) : null,
    bop_floor_heat_w: has('reaQFloHea_y') ? round(s['reaQFloHea_y'], 1) : null,
    bop_setpoint_c: has('oveTSet_u') && s.oveTSet_activate ? round(kToC(s['oveTSet_u']), 2) : (has('reaTSetHea_y') ? round(kToC(s['reaTSetHea_y']), 2) : null),
    bop_override_active: has('oveTSet_activate') ? (s.oveTSet_activate ? 1 : 0) : null,
    bop_baseline_setpoint_c: has('reaTSetHea_y') ? round(kToC(s['reaTSetHea_y']), 2) : null,
    bop_cdl_heating: session.heating ? 1 : 0,
    bop_cdl_cooling: session.cooling ? 1 : 0,
    bop_heat_setpoint_c: session.heatSpC,
    bop_sim_time_h: has('time') ? round(s.time / 3600, 4) : null,
    bop_running: session.status === 'running' ? 1 : 0,
    bop_seq: session.seq,
  };
}

async function writePoints(globalVariables, sdk) {
  if (!globalVariables || typeof globalVariables.byLabel !== 'function') return 0;
  const ts = new Date().toISOString();
  let written = 0;
  for (const [label, value] of Object.entries(pointValues())) {
    if (value === null) continue;
    const v = globalVariables.byLabel(label);
    if (!v) continue;
    if (sdk && sdk.http && typeof sdk.http.post === 'function' && v.uuid) {
      const res = await sdk.http.post('/api/v1/point/data', { uuid: v.uuid, values: [{ ts, real: value }] });
      if (!res || !res.data || res.data.success !== true) throw new Error(`AddPointsData failed for ${label}`);
    } else if (typeof v.write === 'function') {
      await v.write({ real: value });
    }
    written += 1;
  }
  return written;
}

function snapshot() {
  return {
    status: session.status, testid: session.testid, mode: session.mode, period: session.period,
    steps: session.steps, seq: session.seq, error: session.error, kpi: session.kpi, boptest_url: session.url,
    points: pointValues(),
  };
}

async function runHook({ sdk, globalVariables, args } = {}) {
  args = args || {};
  const action = String(args.action || 'status').toLowerCase();
  if (session.busy && action !== 'status') throw new Error('another BOPTEST action is still running');
  session.busy = action !== 'status';
  try {
    if (action === 'start') {
      session.status = 'starting';
      await startSession(args);
      cdlStep(kToC(session.sample[ZONE_K]));
    } else if (action === 'step') {
      if (session.status === 'running') await stepOnce(Math.max(1, Math.round(num(args, 'steps', 1))));
    } else if (action === 'pause' && session.status === 'running') {
      session.status = 'paused';
    } else if (action === 'resume' && session.status === 'paused') {
      session.status = 'running';
    } else if (action === 'setpoint') {
      session.heatSpC = num(args, 'heat_sp_c', session.heatSpC);
      if (args.mode) session.mode = String(args.mode);
    } else if (action === 'release') {
      session.mode = 'baseline';
    } else if (action === 'kpi') {
      if (session.testid) session.kpi = await payload('GET', `kpi/${session.testid}`);
    } else if (action === 'stop') {
      if (session.testid) session.kpi = await payload('GET', `kpi/${session.testid}`).catch(() => null);
      await stopSession();
      session.status = 'stopped';
    } else if (action !== 'status' && action !== 'pause' && action !== 'resume') {
      throw new Error(`unknown action ${action}`);
    }
    if (action !== 'status') session.seq += 1;
    session.error = null;
  } catch (e) {
    session.error = String(e && e.message ? e.message : e);
    session.status = 'failed';
    throw e;
  } finally {
    session.busy = false;
  }
  const written = await writePoints(globalVariables, sdk);
  return { ok: true, action, written, ...snapshot() };
}

module.exports = Object.assign(runHook, { session, TESTCASE, STEP_S });
