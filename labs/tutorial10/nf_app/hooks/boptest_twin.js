// Lesson 10: Normal Framework hook that owns one BOPTEST session and publishes it as NF virtual points.
//
// BOPTEST (IBPSA project1-boptest 0.9.0) runs on the Windows workstation in Docker. This hook runs inside
// Normal Framework (BOSSPI on the bench) and calls the BOPTEST REST API over the LAN, following the client
// contract in normalframework/boptest-sdk (docs/CLIENT_CONTRACT.md): async select, bounded waits, one advance
// at a time, check the returned model time, active zero vs release, stop the session you own.
//
// Trigger on demand:  POST /api/v1/apps/boptest-twin/hooks/boptest-twin   {"action": "step", ...}
// Actions: start | step | pause | resume | release | setpoint | kpi | publish | stop | status
//
// Rules this hook keeps:
//   - status only reads. It never writes points, clears an error or releases the guard.
//   - the guard covers the action AND the publication of its result; a second action is refused meanwhile.
//   - a failed publication is retried with the same values, timestamp and sample id. It never causes an advance.
//   - an advance with an unknown outcome is never repeated; stop the session or start a new one.
//   - the BOPTEST testid is dropped only after BOPTEST confirms that the session is gone.
//   - session state lives in this process. instance_id changes when Normal Framework restarts the hook.
'use strict';

const TESTCASE = 'bestest_hydronic_heat_pump';
const STEP_S = 900;
const ZONE_K = 'reaTZon_y';
const BAND_K = 0.5; // CDL Hysteresis uLow/uHigh from labs/tutorial02/models/HeatingThermostat.mo
const MODES = ['baseline', 'cdl', 'setback']; // bop_mode publishes the index
const MAX_BATCH = 192;
const STOP_TIMEOUT_MS = 60000;
const INSTANCE_ID = Date.now().toString(36) + '-' + Math.random().toString(36).slice(2, 10);

const session = {
  testid: null, url: null, owner: null, status: 'idle', mode: 'cdl', period: 'peak_heat_day',
  heatSpC: 21.0, coolSpC: 24.0, setbackC: 16.0,
  memory: { heating: false, cooling: false }, // hysteresis state after the last APPLIED decision
  sample: null, intervals: [], release: null, steps: 0, seq: 0, sampleId: 0, error: null, kpi: null,
  startTime: null, busy: false, busyAction: null, testDouble: false,
  pending: [], publication: null, result: null,
};

const kToC = (k) => k - 273.15;
const cToK = (c) => c + 273.15;
const round = (x, n = 3) => Math.round(x * 10 ** n) / 10 ** n;
const clone = (x) => (x === undefined ? null : JSON.parse(JSON.stringify(x)));
const message = (e) => String(e && e.message ? e.message : e);

function deepFreeze(x) {
  if (x && typeof x === 'object' && !Object.isFrozen(x)) {
    Object.freeze(x);
    Object.values(x).forEach(deepFreeze);
  }
  return x;
}

function num(args, key, fallback) {
  if (!args || args[key] === undefined || args[key] === '') return fallback;
  const v = Number(args[key]);
  if (!Number.isFinite(v)) throw new Error(key + ' must be a number');
  return v;
}

function modeArg(args, fallback) {
  const mode = args.mode === undefined || args.mode === '' ? fallback : String(args.mode);
  if (!MODES.includes(mode)) throw new Error('unknown mode ' + mode + '; use ' + MODES.join(', '));
  return mode;
}

// --- BOPTEST REST -------------------------------------------------------------------------------
// error.outcome: 'rejected' = BOPTEST answered and did not act; 'unknown' = it may have acted.
function restError(text, outcome, httpStatus) {
  return Object.assign(new Error(text), { outcome, httpStatus });
}

async function boptestAt(base, method, path, body, timeoutMs = 60000) {
  let res;
  let text;
  try {
    res = await fetch(base + '/' + path, {
      method,
      headers: body === undefined ? { Accept: 'application/json' } : { Accept: 'application/json', 'Content-Type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: AbortSignal.timeout(timeoutMs),
    });
    text = await res.text();
  } catch (e) {
    throw restError('BOPTEST ' + method + ' ' + path + ': ' + message(e), 'unknown');
  }
  if (!res.ok) {
    throw restError('BOPTEST ' + method + ' ' + path + ': HTTP ' + res.status + ' ' + text.slice(0, 200),
      res.status >= 400 && res.status < 500 ? 'rejected' : 'unknown', res.status);
  }
  if (path.startsWith('stop/')) return text;
  let json;
  try { json = JSON.parse(text); } catch (e) { throw restError('BOPTEST ' + method + ' ' + path + ': not JSON', 'unknown'); }
  if (json && typeof json === 'object' && 'status' in json && json.status !== 200) {
    throw restError('BOPTEST ' + method + ' ' + path + ': ' + (json.message || json.status),
      json.status >= 400 && json.status < 500 ? 'rejected' : 'unknown', json.status);
  }
  return json;
}

const boptest = (method, path, body, timeoutMs) => boptestAt(session.url, method, path, body, timeoutMs);

async function payload(method, path, body, timeoutMs) {
  const json = await boptest(method, path, body, timeoutMs);
  if (!json || typeof json !== 'object' || !('payload' in json)) {
    throw restError('BOPTEST ' + method + ' ' + path + ': no payload', 'unknown');
  }
  return json.payload;
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const isGone = (e) => e.outcome === 'rejected' && /invalid testid|testid not valid/i.test(e.message);

/** Stop one test and confirm it. If the stop answer is lost, ask BOPTEST whether the test still exists. */
async function confirmStop(url, testid) {
  try {
    await boptestAt(url, 'PUT', 'stop/' + testid, undefined, STOP_TIMEOUT_MS);
    return 'stopped';
  } catch (e) {
    if (isGone(e)) return 'already_gone';
    try {
      await boptestAt(url, 'GET', 'status/' + testid, undefined, STOP_TIMEOUT_MS);
    } catch (probe) {
      if (isGone(probe)) return 'reconciled_gone';
    }
    throw new Error('stop of ' + testid + ' is not confirmed, keeping ownership: ' + e.message);
  }
}

async function stopSession() {
  if (!session.testid) return 'no_session';
  try {
    const how = await confirmStop(session.url, session.testid);
    session.testid = null;
    return how;
  } catch (e) {
    session.status = 'stop_unconfirmed';
    throw e;
  }
}

async function startSession(args) {
  // Check the request first, so that a bad request cannot disturb a running session.
  const url = String(args.boptest_url || session.url || '').replace(/\/+$/, '');
  if (!/^https?:\/\//.test(url)) throw new Error('boptest_url is required, e.g. http://192.168.1.50:5000');
  const mode = modeArg(args, 'cdl');
  const heatSpC = num(args, 'heat_sp_c', 21.0);
  const setbackC = num(args, 'setback_c', 16.0);
  const waitS = num(args, 'wait_s', 600);
  await stopSession(); // throws, and starts nothing, while the previous test is not confirmed stopped
  Object.assign(session, {
    url, mode, heatSpC, setbackC, period: String(args.period || 'peak_heat_day'), owner: args.owner ? String(args.owner) : null,
    memory: { heating: false, cooling: false }, sample: null, intervals: [], release: null, steps: 0, kpi: null,
    error: null, startTime: null, pending: [], publication: null, status: 'starting',
  });
  try {
    const version = await payload('GET', 'version');
    if (version.version !== '0.9.0') throw new Error('expected BOPTEST 0.9.0, got ' + version.version);
    session.testDouble = version.test_double === true;
    const selected = await boptest('POST', 'testcases/' + TESTCASE + '/select-async', undefined, 120000);
    if (!selected || !selected.testid) throw new Error('select-async returned no testid');
    session.testid = String(selected.testid);
    const deadline = Date.now() + waitS * 1000;
    for (;;) {
      const st = await boptest('GET', 'status/' + session.testid);
      if (String(st).toLowerCase() === 'running') break;
      if (Date.now() > deadline) throw new Error('session still ' + st + ' after waiting');
      await sleep(2000);
    }
    await payload('PUT', 'scenario/' + session.testid, { time_period: session.period, electricity_price: 'constant' }, 600000);
    await payload('PUT', 'step/' + session.testid, { step: STEP_S });
    const step = Number(await payload('GET', 'step/' + session.testid));
    if (Math.abs(step - STEP_S) > 1e-6) throw new Error('step is ' + step + ', expected ' + STEP_S);
    session.sample = await advance({}); // one uncommanded step gives the first measurements
    session.startTime = session.sample.time;
    session.status = 'running';
  } catch (e) {
    session.status = 'failed';
    try { await stopSession(); } catch (cleanup) { e.message += '; cleanup: ' + cleanup.message; }
    throw e;
  }
}

async function advance(signals) {
  const before = session.sample ? session.sample.time : null;
  const sample = await payload('POST', 'advance/' + session.testid, signals, 300000);
  if (!sample || !Number.isFinite(sample.time)) throw new Error('advance returned no finite model time');
  if (before !== null && Math.abs(sample.time - before - STEP_S) > 1e-6) {
    throw new Error('model time moved from ' + before + ' to ' + sample.time + ', expected ' + STEP_S + ' s');
  }
  if (!Number.isFinite(sample[ZONE_K])) throw new Error('zone temperature missing or non-finite');
  return sample;
}

// --- Lesson 2 CDL thermostat (HeatingThermostat.mo) ---------------------------------------------
// Pure: the caller decides when the returned memory is committed.
function thermostat(memory, heatSpC, coolSpC, zoneC) {
  const uHeat = heatSpC - zoneC;
  const uCool = zoneC - coolSpC;
  return {
    heating: uHeat > BAND_K ? true : uHeat < -BAND_K ? false : memory.heating,
    cooling: uCool > BAND_K ? true : uCool < -BAND_K ? false : memory.cooling,
  };
}

const decide = (memory, sample) => thermostat(memory, session.heatSpC, session.coolSpC, kToC(sample[ZONE_K]));

/** Overwrite for one interval. In baseline and setback modes the thermostat call is advisory only. */
function override(call) {
  if (session.mode === 'baseline') return { oveTSet_activate: 0 };
  const target = session.mode === 'cdl' && call.heating ? session.heatSpC : session.setbackC;
  return { oveTSet_u: round(cToK(target), 2), oveTSet_activate: 1 };
}

/** Advance one interval and record the command that was applied separately from the decision that follows. */
async function stepOnce() {
  const start = session.sample;
  const prior = { ...session.memory };
  const applied = decide(prior, start);
  const signals = override(applied);
  let sample;
  try {
    sample = await advance(signals);
  } catch (e) {
    // Without an answer the model may or may not have moved, so this session is never advanced again.
    session.status = e.outcome === 'unknown' ? 'advance_unknown' : 'failed';
    throw e;
  }
  session.sample = sample;
  session.memory = applied;
  session.steps += 1;
  const release = session.release;
  if (release && !release.applied && signals.oveTSet_activate === 0) {
    release.returned_activate = Number.isFinite(sample.oveTSet_activate) ? sample.oveTSet_activate : null;
    release.applied = release.returned_activate === 0;
    release.applied_start_s = start.time;
    release.applied_end_s = sample.time;
  }
  return {
    index: session.steps,
    start_time_s: start.time,
    input_temp_k: start[ZONE_K],
    input_temp_c: round(kToC(start[ZONE_K])),
    heat_sp_c: session.heatSpC,
    cool_sp_c: session.coolSpC,
    prior_memory: prior,
    mode: session.mode,
    applied_call: { ...applied, advisory: session.mode !== 'cdl' },
    actual_override_payload: signals,
    end_time_s: sample.time,
    result: measured(sample),
    next_call: decide(applied, sample),
  };
}

// --- NF virtual points -------------------------------------------------------------------------
function measured(s) {
  const c = (k, n = 3) => (Number.isFinite(s[k]) ? round(kToC(s[k]), n) : null);
  const w = (k) => (Number.isFinite(s[k]) ? round(s[k], 1) : null);
  return {
    bop_zone_temp_c: c(ZONE_K),
    bop_outdoor_temp_c: c('weaSta_reaWeaTDryBul_y'),
    bop_supply_water_c: c('reaTSup_y'),
    bop_hp_power_w: w('reaPHeaPum_y'),
    bop_floor_heat_w: w('reaQFloHea_y'),
    // BOPTEST returns the overwrite block OUTPUT as oveTSet_u: the external value while active, the
    // native signal while released. It is a different signal from the schedule reaTSetHea_y below.
    bop_setpoint_c: c('oveTSet_u', 2),
    bop_override_active: Number.isFinite(s.oveTSet_activate) ? (s.oveTSet_activate ? 1 : 0) : null,
    bop_baseline_setpoint_c: c('reaTSetHea_y', 2),
    bop_sim_time_h: Number.isFinite(s.time) ? round(s.time / 3600, 4) : null,
  };
}

function controlValues() {
  return {
    bop_heat_setpoint_c: session.heatSpC,
    bop_mode: MODES.indexOf(session.mode),
    bop_running: session.status === 'running' ? 1 : 0,
  };
}

function pointValues() {
  const last = session.intervals[session.intervals.length - 1];
  const next = session.sample ? decide(session.memory, session.sample) : { heating: false, cooling: false };
  return {
    ...measured(session.sample || {}),
    ...controlValues(),
    // Call applied during the interval that produced this sample (0 for the first, uncommanded sample).
    bop_cdl_heating: last && last.applied_call.heating ? 1 : 0,
    bop_cdl_cooling: last && last.applied_call.cooling ? 1 : 0,
    // Decision for the following interval at the present setpoint.
    bop_next_heating: next.heating ? 1 : 0,
    bop_next_cooling: next.cooling ? 1 : 0,
  };
}

/** Write one immutable publication. The sample id goes last, and only after every other write is acknowledged. */
async function writePublication(pub, globalVariables, sdk) {
  const report = {
    kind: pub.kind, ts: pub.ts, sample_id: pub.sampleId, complete: false, sample_id_written: false,
    acknowledged: [], unavailable: [], missing: [], unsupported: [], failed: [],
  };
  if (!globalVariables || typeof globalVariables.byLabel !== 'function') return { ...report, state: 'unconfigured' };
  const write = async (label, value) => {
    const v = globalVariables.byLabel(label);
    if (!v) { report.missing.push(label); return false; }
    try {
      if (sdk && sdk.http && typeof sdk.http.post === 'function' && v.uuid) {
        const res = await sdk.http.post('/api/v1/point/data', { uuid: v.uuid, values: [{ ts: pub.ts, real: value }] });
        if (!res || !res.data || res.data.success !== true) throw new Error('write not acknowledged');
      } else if (typeof v.write === 'function') {
        if ((await v.write({ real: value })) === false) throw new Error('write not acknowledged');
      } else {
        report.unsupported.push(label);
        return false;
      }
    } catch (e) {
      report.failed.push({ label, error: message(e) });
      return false;
    }
    report.acknowledged.push({ label, uuid: v.uuid || null, value });
    return true;
  };
  for (const [label, value] of Object.entries(pub.values)) {
    if (value === null) report.unavailable.push(label); // keeps its older timestamp in NF, so readers see it as stale
    else await write(label, value);
  }
  const ok = report.acknowledged.length > 0 && !report.missing.length && !report.unsupported.length && !report.failed.length;
  if (ok && pub.kind === 'sample') report.sample_id_written = await write('bop_seq', pub.sampleId);
  report.complete = ok && (pub.kind !== 'sample' || report.sample_id_written);
  return { ...report, state: report.complete ? 'complete' : 'incomplete' };
}

/** Write queued publications in order. An incomplete one stays queued and is retried with its own timestamp. */
async function flush(globalVariables, sdk) {
  while (session.pending.length) {
    session.publication = await writePublication(session.pending[0], globalVariables, sdk);
    if (session.publication.state === 'incomplete') return false;
    session.pending.shift();
  }
  return true;
}

const publicationError = () => {
  const p = session.publication;
  return new Error('publication of sample ' + p.sample_id + ' is incomplete (missing ' + p.missing.length + ', unsupported ' +
    p.unsupported.length + ', failed ' + p.failed.length + '); the model already advanced, retry with action=publish');
};

function snapshot() {
  return {
    status: session.status, busy: session.busy, busy_action: session.busyAction, instance_id: INSTANCE_ID,
    testid: session.testid, owner: session.owner, mode: session.mode, period: session.period, step_s: STEP_S,
    steps: session.steps, seq: session.seq, sample_id: session.sampleId, error: session.error, kpi: clone(session.kpi),
    boptest_url: session.url, test_double: session.testDouble, release: clone(session.release),
    publication_pending: session.pending.length > 0, publication: clone(session.publication), points: pointValues(),
  };
}

function queue(kind) {
  if (kind === 'sample') session.sampleId += 1;
  session.pending = session.pending.filter((p) => p.kind === 'sample'); // newer control values replace older ones
  const values = kind === 'sample' ? pointValues() : controlValues();
  session.pending.push(deepFreeze({ kind, ts: new Date().toISOString(), sampleId: session.sampleId, values }));
}

/** Freeze what this action did. Later actions and polls cannot change it. */
function capture(action, extra) {
  session.seq += 1;
  const { publication, publication_pending, busy, busy_action, ...state } = snapshot();
  session.result = deepFreeze(clone({ action, ...extra, ...state }));
}

async function perform(action, args, io) {
  if (action === 'publish' || (action === 'step' && session.pending.some((p) => p.kind === 'sample'))) {
    // The last advance succeeded but its points did not: publish them. No second advance.
    const had = session.pending.length > 0;
    if (!(await flush(io.globalVariables, io.sdk))) throw publicationError();
    return { ...(session.result || snapshot()), action, advanced: 0, publication_retry: had };
  }
  let kind = 'control';
  let extra = {};
  if (action === 'start') {
    await startSession(args);
    kind = 'sample';
  } else if (action === 'step') {
    if (!session.testid) throw new Error('no BOPTEST session; action=start first');
    if (session.status !== 'running') throw new Error('session is ' + session.status + '; it can not be advanced');
    const n = num(args, 'steps', 1);
    if (!Number.isInteger(n) || n < 1 || n > MAX_BATCH) throw new Error('steps must be a whole number from 1 to ' + MAX_BATCH);
    const done = [];
    let failure = null;
    try {
      while (done.length < n) {
        done.push(await stepOnce());
        session.intervals = done;
      }
    } catch (e) { failure = e; }
    if (failure) {
      // Keep and publish the intervals that did complete, then report the failure.
      session.error = message(failure);
      if (done.length) {
        queue('sample');
        capture(action, { advanced: done.length, intervals: done });
        await flush(io.globalVariables, io.sdk);
      }
      throw failure;
    }
    kind = 'sample';
    extra = { advanced: n, intervals: done };
  } else if (action === 'pause') {
    if (session.status === 'running') session.status = 'paused';
  } else if (action === 'resume') {
    if (session.status === 'paused') session.status = 'running';
  } else if (action === 'setpoint') {
    const heatSpC = num(args, 'heat_sp_c', session.heatSpC);
    session.mode = modeArg(args, session.mode);
    session.heatSpC = heatSpC;
  } else if (action === 'release') {
    session.release = {
      requested: true, requested_at_s: session.sample ? session.sample.time : null,
      override_was_active: Boolean(session.sample && session.sample.oveTSet_activate),
      applied: false, returned_activate: null, applied_start_s: null, applied_end_s: null,
      physical_recovery: 'not_assessed', // needs a matched native run, see fpt.py
    };
    session.mode = 'baseline';
  } else if (action === 'kpi') {
    if (!session.testid) throw new Error('no BOPTEST session; action=start first');
    session.kpi = await payload('GET', 'kpi/' + session.testid);
  } else if (action === 'stop') {
    if (args.owner && session.testid && session.owner !== String(args.owner)) {
      throw new Error('session ' + session.testid + ' belongs to another owner; not stopped');
    }
    let stop;
    if (!session.testid && args.testid && args.boptest_url) {
      // This hook instance restarted and forgot the test; the caller still knows it.
      stop = await confirmStop(String(args.boptest_url).replace(/\/+$/, ''), String(args.testid));
    } else {
      if (session.testid && args.testid && session.testid !== String(args.testid)) {
        throw new Error('session is ' + session.testid + ', not ' + args.testid + '; not stopped');
      }
      if (session.testid) session.kpi = await payload('GET', 'kpi/' + session.testid).catch(() => null);
      stop = await stopSession();
    }
    session.status = 'stopped';
    extra = { stop };
  } else {
    throw new Error('unknown action ' + action);
  }
  session.error = null;
  queue(kind);
  capture(action, extra);
  const published = await flush(io.globalVariables, io.sdk);
  if (!published && kind === 'sample') throw publicationError();
  return session.result;
}

async function runHook({ sdk, globalVariables, args } = {}) {
  args = args || {};
  const action = String(args.action || 'status').toLowerCase();
  const requestId = args.request_id ? String(args.request_id) : null;
  const tag = requestId ? ' [request_id=' + requestId + ']' : '';
  if (action === 'status') {
    return { ok: true, action, request_id: requestId, read_only: true, written: 0, last_result: clone(session.result), ...snapshot() };
  }
  if (session.busy) throw new Error('another BOPTEST action is still running (' + session.busyAction + ')' + tag);
  session.busy = true;
  session.busyAction = action;
  try {
    const result = await perform(action, args, { globalVariables, sdk });
    session.error = null;
    return {
      ok: true, request_id: requestId, ...clone(result), error: null, publication: clone(session.publication),
      publication_pending: session.pending.length > 0,
      written: session.publication ? session.publication.acknowledged.length : 0,
    };
  } catch (e) {
    session.error = message(e);
    throw new Error(session.error + tag);
  } finally {
    session.busy = false;
    session.busyAction = null;
  }
}

module.exports = Object.assign(runHook, { session, thermostat, TESTCASE, STEP_S, MODES, INSTANCE_ID });
