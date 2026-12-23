// Lesson 5 / Lesson 8 Normal Framework Read/Write control bar for the Unity WebGL viewer.
(function () {
  const bar = document.createElement('div');
  bar.id = 'nf-control-bar';
  bar.style.cssText = [
    'position:fixed', 'top:0', 'left:0', 'right:0', 'z-index:9999',
    'display:flex', 'flex-wrap:wrap', 'align-items:center', 'gap:8px',
    'padding:8px 12px', 'background:rgba(15,23,42,0.92)', 'color:#e2e8f0',
    'font:13px/1.3 system-ui,-apple-system,sans-serif', 'border-bottom:1px solid #334155',
    'backdrop-filter:blur(6px)'
  ].join(';');

  const btnStyle = 'padding:4px 9px;border:1px solid #475569;border-radius:5px;background:#1e293b;color:#f8fafc;cursor:pointer;font-size:12px;';
  const inpStyle = 'width:58px;padding:3px 5px;border:1px solid #475569;border-radius:4px;background:#0f172a;color:#f8fafc;font-size:12px;';

  bar.innerHTML = [
    '<strong style="color:#38bdf8">NF Bridge</strong>',
    '<span id="nf-badge" style="padding:2px 7px;border-radius:999px;background:#334155;font-size:11px">checking...</span>',
    '<span style="opacity:.4">|</span>',
    '<button id="nf-btn-heat" style="' + btnStyle + '">Heat Blast</button>',
    '<button id="nf-btn-cool" style="' + btnStyle + '">Cool Blast</button>',
    '<button id="nf-btn-off" style="' + btnStyle + '">Off</button>',
    '<button id="nf-btn-rel" style="' + btnStyle + '">Release (21/24)</button>',
    '<label style="font-size:12px">H:<input id="nf-hsp" type="number" step="0.5" value="21" style="' + inpStyle + '"></label>',
    '<label style="font-size:12px">C:<input id="nf-csp" type="number" step="0.5" value="24" style="' + inpStyle + '"></label>',
    '<button id="nf-btn-sp" style="' + btnStyle + '">Write SP</button>',
    '<span style="opacity:.4">|</span>',
    '<button id="nf-btn-stream" style="' + btnStyle + 'background:#0369a1">Stream Live NF</button>',
    '<button id="nf-btn-ep" style="' + btnStyle + '">EnergyPlus</button>',
    '<button id="nf-btn-stop" style="' + btnStyle + '">Stop</button>',
    '<span id="nf-readout" style="margin-left:auto;font-family:ui-monospace,monospace;font-size:12px;color:#cbd5e1"></span>',
  ].join('');
  document.body.appendChild(bar);

  const badge = document.getElementById('nf-badge');
  const readout = document.getElementById('nf-readout');
  const hsp = document.getElementById('nf-hsp');
  const csp = document.getElementById('nf-csp');
  let lastZoneC = 20.0;

  function fmt(pts, key) {
    const p = pts && pts[key];
    return p && p.value !== null && p.value !== undefined ? Number(p.value).toFixed(1) : '--';
  }

  async function refresh() {
    try {
      const r = await fetch('/api/nf/status', { cache: 'no-store' });
      const d = await r.json();
      if (!d.configured) {
        badge.textContent = 'NF_URL unset';
        badge.style.background = '#475569';
        readout.textContent = 'Set NF_URL to connect live NF points';
        return;
      }
      if (!d.connected) {
        badge.textContent = 'NF offline';
        badge.style.background = '#991b1b';
        readout.textContent = d.error || 'Cannot reach NF';
        return;
      }
      badge.textContent = 'NF live (' + d.app_id + ')';
      badge.style.background = '#166534';
      const pts = d.points || {};
      if (pts.fpt_zone_temp_c && pts.fpt_zone_temp_c.value != null) lastZoneC = pts.fpt_zone_temp_c.value;
      readout.textContent =
        'Zone ' + fmt(pts, 'fpt_zone_temp_c') + 'C | Supply ' + fmt(pts, 'fpt_supply_temp_c') +
        'C | SP ' + fmt(pts, 'fpt_heat_setpoint_c') + '/' + fmt(pts, 'fpt_cool_setpoint_c') +
        'C | Heat=' + fmt(pts, 'fpt_heating') + ' Cool=' + fmt(pts, 'fpt_cooling') + ' | preview rule, not EnergyPlus';
    } catch (e) {
      badge.textContent = 'Bridge err';
      badge.style.background = '#991b1b';
    }
  }

  async function writeNf(payload) {
    badge.textContent = 'writing...';
    badge.style.background = '#92400e';
    try {
      const r = await fetch('/api/nf/write', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(Object.assign({ zone_temp_c: lastZoneC }, payload)),
      });
      if (!r.ok) throw new Error(await r.text());
      await refresh();
    } catch (e) {
      badge.textContent = 'Write err';
      badge.style.background = '#991b1b';
      readout.textContent = String(e.message || e);
    }
  }

  document.getElementById('nf-btn-heat').onclick = () => writeNf({ mode: 'heat', elapsed: 3600 });
  document.getElementById('nf-btn-cool').onclick = () => writeNf({ mode: 'cool', elapsed: 10800 });
  document.getElementById('nf-btn-off').onclick = () => writeNf({ mode: 'off', elapsed: 7200 });
  document.getElementById('nf-btn-rel').onclick = () => writeNf({ mode: 'release', elapsed: 18000 });
  document.getElementById('nf-btn-sp').onclick = () => writeNf({
    mode: 'release',
    elapsed: 18000,
    heat_setpoint_c: Number(hsp.value),
    cool_setpoint_c: Number(csp.value),
  });
  document.getElementById('nf-btn-stream').onclick = () => fetch('/api/live/start?mode=nf', { method: 'POST' }).then(refresh);
  document.getElementById('nf-btn-ep').onclick = () => fetch('/api/live/start?mode=energyplus', { method: 'POST' });
  document.getElementById('nf-btn-stop').onclick = () => fetch('/api/live/stop', { method: 'POST' });

  refresh();
  setInterval(refresh, 4000);
})();
