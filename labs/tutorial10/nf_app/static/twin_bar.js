// Lesson 10 control bar: the browser talks only to the Normal Framework API (same origin as this page).
// Commands trigger the boptest-twin hook; NF's hook calls BOPTEST. Live playback steps the model on a timer.
(function () {
  const APP = 'boptest-twin';
  const HOOK = `/api/v1/apps/${APP}/hooks/${APP}`;
  const params = new URLSearchParams(location.search);
  const BOPTEST_URL = params.get('boptest') || localStorage.getItem('boptest_url') || '';

  if ('serviceWorker' in navigator) {
    navigator.serviceWorker.register('unity_bridge_sw.js').catch((e) => console.warn('service worker', e));
  }

  const bar = document.createElement('div');
  bar.style.cssText = 'position:fixed;top:0;left:0;right:0;z-index:9999;display:flex;flex-wrap:wrap;align-items:center;' +
    'gap:8px;padding:8px 12px;background:rgba(15,23,42,0.92);color:#e2e8f0;font:13px/1.3 system-ui,sans-serif;border-bottom:1px solid #334155';
  const btn = 'padding:4px 9px;border:1px solid #475569;border-radius:5px;background:#1e293b;color:#f8fafc;cursor:pointer;font-size:12px;';
  bar.innerHTML = [
    '<strong style="color:#38bdf8">NF + BOPTEST</strong>',
    '<span id="tw-badge" style="padding:2px 7px;border-radius:999px;background:#334155;font-size:11px">idle</span>',
    '<select id="tw-mode" style="' + btn + '"><option value="cdl">CDL thermostat</option><option value="baseline">BOPTEST baseline</option><option value="setback">Setback 16 C</option></select>',
    '<button id="tw-start" style="' + btn + 'background:#0369a1">Start peak heat day</button>',
    '<button id="tw-play" style="' + btn + '">Live play</button>',
    '<button id="tw-step" style="' + btn + '">Step 15 min</button>',
    '<button id="tw-release" style="' + btn + '">Release to baseline</button>',
    '<button id="tw-stop" style="' + btn + '">Stop</button>',
    '<label style="font-size:12px">Heat SP <input id="tw-sp" type="number" step="0.5" value="21" style="width:56px"></label>',
    '<button id="tw-sp-write" style="' + btn + '">Write SP</button>',
    '<span id="tw-readout" style="margin-left:auto;font-family:ui-monospace,monospace;font-size:12px;color:#cbd5e1"></span>',
  ].join('');
  document.body.appendChild(bar);

  let playing = false;
  let latest = null;

  async function trigger(args) {
    const badge = document.getElementById('tw-badge');
    badge.textContent = args.action + '...';
    const r = await fetch(HOOK, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(args) });
    if (!r.ok) { badge.textContent = 'hook HTTP ' + r.status; return null; }
    const pid = String((await r.json()).pid || '');
    for (let i = 0; i < 900; i++) {
      await new Promise((res) => setTimeout(res, 1000));
      const runs = await (await fetch(`/api/v1/apps/${APP}/hooks/${APP}/runs?page_size=1&include_results=true`, { cache: 'no-store' })).json();
      const run = (runs.runs || [])[0];
      if (run && (!pid || String(run.pid) === pid) && ['STATE_SUCCESS', 'STATE_FAILED', 'STATE_ABORTED'].includes(run.state)) {
        latest = run.results || run.result || latest;
        if (typeof latest === 'string') { try { latest = JSON.parse(latest); } catch (e) { /* keep */ } }
        badge.textContent = run.state === 'STATE_SUCCESS' ? ((latest && latest.status) || 'ok') : run.state;
        return run;
      }
    }
    badge.textContent = 'hook timeout';
    return null;
  }

  async function refreshPoints() {
    const pts = {};
    const page = await (await fetch('/api/v1/point/points?layer=automation&page_size=200', { cache: 'no-store' })).json();
    for (const p of page.points || []) {
      const lv = p.latestValue || {};
      const v = [lv.double, lv.real, lv.int, lv.value].find((x) => x !== undefined && x !== null);
      if (String(p.name || '').startsWith('bop_')) pts[p.name] = v;
    }
    const f = (k, n = 1) => (pts[k] === undefined ? '--' : Number(pts[k]).toFixed(n));
    document.getElementById('tw-readout').textContent =
      `t ${f('bop_sim_time_h')} h | zone ${f('bop_zone_temp_c')} C | outdoor ${f('bop_outdoor_temp_c')} C | ` +
      `HP ${pts.bop_hp_power_w === undefined ? '--' : (pts.bop_hp_power_w / 1000).toFixed(2)} kW | CDL heat ${pts.bop_cdl_heating ? 'ON' : 'OFF'}`;
  }

  document.getElementById('tw-start').onclick = () => {
    const url = BOPTEST_URL || prompt('BOPTEST URL, e.g. http://192.168.1.50:5000', 'http://127.0.0.1:5000');
    if (!url) return;
    localStorage.setItem('boptest_url', url);
    trigger({ action: 'start', boptest_url: url, mode: document.getElementById('tw-mode').value,
      heat_sp_c: document.getElementById('tw-sp').value }).then(refreshPoints);
  };
  document.getElementById('tw-step').onclick = () => trigger({ action: 'step' }).then(refreshPoints);
  document.getElementById('tw-release').onclick = () => trigger({ action: 'release' }).then(refreshPoints);
  document.getElementById('tw-stop').onclick = () => { playing = false; trigger({ action: 'stop' }).then(refreshPoints); };
  document.getElementById('tw-sp-write').onclick = () => trigger({ action: 'setpoint', heat_sp_c: document.getElementById('tw-sp').value });
  document.getElementById('tw-play').onclick = async (ev) => {
    playing = !playing;
    ev.target.textContent = playing ? 'Pause live' : 'Live play';
    while (playing) {
      await trigger({ action: 'step' });
      await refreshPoints();
      await new Promise((r) => setTimeout(r, 500));
    }
  };
  refreshPoints().catch(() => { document.getElementById('tw-badge').textContent = 'NF API unreachable'; });
  setInterval(() => refreshPoints().catch(() => {}), 5000);
})();
