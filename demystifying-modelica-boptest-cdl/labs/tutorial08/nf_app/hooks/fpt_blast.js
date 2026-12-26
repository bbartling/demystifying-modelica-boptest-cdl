// Lesson 8: CDL BlastTest.mo -> Normal Framework (NF) 3.10.x hook + offline self-test.
//
// In Normal Framework, NF invokes module.exports({ points, sdk, groupVariables, globalVariables, config, args }).
// Locally, run `node labs/tutorial08/normal_hook.js` to verify all 144 ten-minute steps and a mock NF run.
'use strict';

// Matches labs/heat_pump_idf.py cdl_operating_setpoints() and house.json native defaults.
const SETPOINTS = {
  forceHeat: { heat_sp_c: 35.0, cool_sp_c: 45.0, hp_avail: 1.0 },
  forceCool: { heat_sp_c: 12.0, cool_sp_c: 20.0, hp_avail: 1.0 },
  idleOff:   { heat_sp_c: 10.0, cool_sp_c: 32.0, hp_avail: 0.0 },
  native:    { heat_sp_c: 21.0, cool_sp_c: 24.0, hp_avail: 1.0 },
};

/**
 * Exact JavaScript equivalent of labs/tutorial08/models/BlastTest.mo.
 * Thresholds match the five CDL GreaterThreshold / LessThreshold blocks (seconds).
 */
function stepBlast(elapsed) {
  if (!Number.isFinite(elapsed) || elapsed < 0) {
    throw new Error(`Invalid elapsed seconds: ${elapsed}`);
  }
  const a = elapsed > 3599.5;
  const b = elapsed < 7199.5;
  const c = elapsed > 10799.5;
  const d = elapsed < 14399.5;
  const e = elapsed < 17999.5;
  return {
    active: e,
    heating: a && b,
    cooling: c && d,
  };
}

/** Map CDL Boolean calls to zone thermostat setpoints (C) and heat-pump availability (0/1). */
function cdlOperatingSetpoints(heating, cooling, active = true) {
  if (heating && cooling) {
    throw new Error('heating and cooling cannot both be ON');
  }
  if (!active) return { ...SETPOINTS.native };
  if (heating) return { ...SETPOINTS.forceHeat };
  if (cooling) return { ...SETPOINTS.forceCool };
  return { ...SETPOINTS.idleOff };
}

function numArg(args, key, fallback) {
  if (!args || args[key] === undefined || args[key] === '') return fallback;
  const v = Number(args[key]);
  return Number.isFinite(v) ? v : fallback;
}

const round2 = (x) => Math.round(x * 100) / 100;

/**
 * Evaluate one functional performance test (FPT) step from NF StartHook args.
 * Supported args.mode: "schedule" (default), "heat", "cool", "off", "release".
 */
function evaluateFptArgs(args = {}) {
  const mode = String(args.mode || 'schedule').toLowerCase().trim();
  const elapsed = numArg(args, 'elapsed', 0);

  let state;
  if (mode === 'heat') {
    state = { active: true, heating: true, cooling: false };
  } else if (mode === 'cool') {
    state = { active: true, heating: false, cooling: true };
  } else if (mode === 'off') {
    state = { active: true, heating: false, cooling: false };
  } else if (mode === 'release') {
    state = { active: false, heating: false, cooling: false };
  } else if (mode === 'schedule') {
    state = stepBlast(elapsed);
  } else {
    throw new Error(`Unsupported mode "${mode}". Use schedule, heat, cool, off, or release.`);
  }

  const sp = cdlOperatingSetpoints(state.heating, state.cooling, state.active);
  const heatSp = numArg(args, 'heat_setpoint_c', sp.heat_sp_c);
  const coolSp = numArg(args, 'cool_setpoint_c', sp.cool_sp_c);
  const outdoorC = numArg(args, 'outdoor_temp_c', 0.0);
  const prevZoneC = numArg(args, 'zone_temp_c', 20.0);

  // Simple first-order virtual room preview for NF virtual points (EnergyPlus owns the real physics).
  let supplyC = prevZoneC;
  let nextZoneC = prevZoneC;
  if (state.heating) {
    supplyC = 32.0;
    nextZoneC = Math.min(heatSp, prevZoneC + 1.2);
  } else if (state.cooling) {
    supplyC = 14.5;
    nextZoneC = Math.max(coolSp - 4.0, prevZoneC - 1.0);
  } else if (!state.active) {
    const target = Math.min(Math.max(prevZoneC, heatSp), coolSp);
    supplyC = prevZoneC < heatSp ? 30.5 : prevZoneC > coolSp ? 15.0 : prevZoneC;
    nextZoneC = prevZoneC + (target - prevZoneC) * 0.35;
  } else {
    supplyC = prevZoneC;
    nextZoneC = prevZoneC + (outdoorC - prevZoneC) * 0.05;
  }

  return {
    mode,
    elapsed_s: elapsed,
    active: state.active,
    heating: state.heating,
    cooling: state.cooling,
    heat_setpoint_c: round2(heatSp),
    cool_setpoint_c: round2(coolSp),
    hp_avail: sp.hp_avail,
    zone_temp_c: round2(nextZoneC),
    supply_temp_c: round2(supplyC),
    outdoor_temp_c: round2(outdoorC),
  };
}

/**
 * Normal Framework Applications SDK hook entrypoint.
 * Writes only to this hook's declared virtual globalVariables points (never touches field BACnet points).
 */
async function runHook({ points, sdk, groupVariables, globalVariables, config, args } = {}) {
  const step = evaluateFptArgs(args || {});
  const writes = [
    ['fpt_active', step.active ? 1 : 0],
    ['fpt_heating', step.heating ? 1 : 0],
    ['fpt_cooling', step.cooling ? 1 : 0],
    ['fpt_heat_setpoint_c', step.heat_setpoint_c],
    ['fpt_cool_setpoint_c', step.cool_setpoint_c],
    ['fpt_hp_avail', step.hp_avail],
    ['fpt_zone_temp_c', step.zone_temp_c],
    ['fpt_supply_temp_c', step.supply_temp_c],
    ['fpt_elapsed_s', step.elapsed_s],
  ];

  const ts = new Date().toISOString();
  const written = {};
  let writePath = 'none';

  if (globalVariables && typeof globalVariables.byLabel === 'function') {
    for (const [label, value] of writes) {
      const v = globalVariables.byLabel(label);
      if (!v) continue;
      if (sdk && sdk.http && typeof sdk.http.post === 'function' && v.uuid) {
        writePath = 'sdk.http AddPointsData';
        const res = await sdk.http.post('/api/v1/point/data', {
          uuid: v.uuid,
          values: [{ ts, real: value }],
        });
        if (!res || !res.data || res.data.success !== true) {
          throw new Error(`AddPointsData failed for ${label} (${v.uuid}): ${JSON.stringify(res && res.data)}`);
        }
      } else if (typeof v.write === 'function') {
        writePath = 'variable.write';
        await v.write({ real: value });
      }
      written[label] = value;
    }
  }

  return {
    ok: true,
    ts,
    write_path: writePath,
    ...step,
    written_count: Object.keys(written).length,
  };
}

module.exports = Object.assign(runHook, {
  SETPOINTS,
  stepBlast,
  cdlOperatingSetpoints,
  evaluateFptArgs,
});

if (require.main === module) {
  const assert = require('node:assert/strict');

  // 1. Verify all 144 ten-minute steps against BlastTest.mo schedule.
  for (let k = 0; k < 144; k++) {
    assert.deepEqual(stepBlast(k * 600), {
      active: k < 30,
      heating: k >= 6 && k < 12,
      cooling: k >= 18 && k < 24,
    });
  }

  // 2. Verify setpoint mapping and mutual exclusion.
  assert.deepEqual(cdlOperatingSetpoints(true, false, true), SETPOINTS.forceHeat);
  assert.deepEqual(cdlOperatingSetpoints(false, true, true), SETPOINTS.forceCool);
  assert.deepEqual(cdlOperatingSetpoints(false, false, true), SETPOINTS.idleOff);
  assert.deepEqual(cdlOperatingSetpoints(false, false, false), SETPOINTS.native);
  assert.throws(() => cdlOperatingSetpoints(true, true, true));

  // 3. Exercise the NF hook entrypoint against an in-memory mock NF context.
  (async () => {
    const store = new Map();
    const labels = [
      'fpt_active', 'fpt_heating', 'fpt_cooling',
      'fpt_heat_setpoint_c', 'fpt_cool_setpoint_c', 'fpt_hp_avail',
      'fpt_zone_temp_c', 'fpt_supply_temp_c', 'fpt_elapsed_s',
    ];
    const vars = new Map(labels.map((l) => [l, { uuid: `mock-${l}` }]));
    const mockCtx = (args) => ({
      args,
      globalVariables: { byLabel: (l) => vars.get(l) },
      sdk: {
        http: {
          post: async (path, body) => {
            assert.equal(path, '/api/v1/point/data');
            store.set(body.uuid, body.values[0].real);
            return { data: { success: true } };
          },
        },
      },
    });

    const heatRes = await runHook(mockCtx({ mode: 'heat', elapsed: '3600', zone_temp_c: '20' }));
    assert.equal(heatRes.heating, true);
    assert.equal(heatRes.heat_setpoint_c, 35);
    assert.equal(heatRes.written_count, 9);
    assert.equal(store.get('mock-fpt_heat_setpoint_c'), 35);

    const coolRes = await runHook(mockCtx({ mode: 'cool', elapsed: '10800', zone_temp_c: '24' }));
    assert.equal(coolRes.cooling, true);
    assert.equal(coolRes.cool_setpoint_c, 20);

    const relRes = await runHook(mockCtx({ mode: 'release', elapsed: '18000', zone_temp_c: '19' }));
    assert.equal(relRes.active, false);
    assert.equal(relRes.heat_setpoint_c, 21);
    assert.equal(relRes.cool_setpoint_c, 24);

    console.log('PASS: JS schedule (144 steps) + NF hook mock verified');
  })().catch((err) => {
    console.error(err);
    process.exit(1);
  });
}
