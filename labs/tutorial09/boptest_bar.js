// Lesson 9 BOPTEST control bar for the Lesson 5 Unity WebGL viewer (served by flask_app.py).
(function () {
  const bar = document.createElement('div');
  bar.id = 'boptest-control-bar';
  bar.style.cssText = 'position:fixed;top:0;left:0;right:0;z-index:9999;display:flex;flex-wrap:wrap;align-items:center;' +
    'gap:8px;padding:8px 12px;background:rgba(15,23,42,0.92);color:#e2e8f0;font:13px/1.3 system-ui,sans-serif;border-bottom:1px solid #334155';
  const btn = 'padding:4px 9px;border:1px solid #475569;border-radius:5px;background:#1e293b;color:#f8fafc;cursor:pointer;font-size:12px;';
  bar.innerHTML = [
    '<strong style="color:#38bdf8">BOPTEST</strong>',
    '<span id="bt-badge" style="padding:2px 7px;border-radius:999px;background:#334155;font-size:11px">idle</span>',
    '<select id="bt-mode" style="' + btn + '"><option value="cdl">CDL thermostat</option><option value="baseline">BOPTEST baseline</option><option value="setback">Setback 16 C</option></select>',
    '<button id="bt-start" style="' + btn + 'background:#0369a1">Start peak heat day</button>',
    '<button id="bt-pause" style="' + btn + '">Pause / Resume</button>',
    '<button id="bt-stop" style="' + btn + '">Stop</button>',
    '<label style="font-size:12px">Heat SP <input id="bt-sp" type="number" step="0.5" value="21" style="width:56px"></label>',
    '<button id="bt-sp-write" style="' + btn + '">Write SP</button>',
    '<span id="bt-readout" style="margin-left:auto;font-family:ui-monospace,monospace;font-size:12px;color:#cbd5e1"></span>',
    '<span style="flex-basis:100%;font-size:11px;color:#fbbf24">Data: BOPTEST bestest_hydronic_heat_pump through Flask, not EnergyPlus. ' +
      'The house is the Lesson 1 geometry, for display only. Viewer panel in °F, this bar in °C.</span>',
  ].join('');
  document.body.appendChild(bar);

  const post = (body) => fetch('api/boptest/command', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
  }).then(refresh);
  document.getElementById('bt-start').onclick = () => post({ action: 'start', mode: document.getElementById('bt-mode').value,
    heat_sp_c: Number(document.getElementById('bt-sp').value) });
  document.getElementById('bt-pause').onclick = async () => {
    const s = await (await fetch('api/boptest/status')).json();
    post({ action: s.status === 'paused' ? 'resume' : 'pause' });
  };
  document.getElementById('bt-stop').onclick = () => post({ action: 'stop' });
  document.getElementById('bt-sp-write').onclick = () => post({ action: 'setpoint', heat_sp_c: Number(document.getElementById('bt-sp').value) });

  async function refresh() {
    try {
      const d = await (await fetch('api/boptest/status', { cache: 'no-store' })).json();
      const badge = document.getElementById('bt-badge');
      badge.textContent = d.status + (d.mode ? ' / ' + d.mode : '');
      badge.style.background = d.status === 'failed' ? '#991b1b' : (d.status === 'running' ? '#166534' : '#334155');
      const r = d.latest;
      const kpi = d.kpi ? ' | energy ' + Number(d.kpi.ener_tot).toFixed(2) + ' kWh/m2, discomfort ' + Number(d.kpi.tdis_tot).toFixed(2) + ' Kh/zone' : '';
      document.getElementById('bt-readout').textContent = d.error ? d.error : (r
        ? r.clock + ' | zone ' + r.zone_C.toFixed(1) + ' C | outdoor ' + r.outdoor_C.toFixed(1) + ' C | HP ' + (r.hp_power_W / 1000).toFixed(2) +
          ' kW | CDL heat ' + (d.cdl_heating ? 'ON' : 'OFF') + kpi
        : 'Press Start. Tick "Live" in the viewer to follow the house.');
    } catch (e) {
      document.getElementById('bt-badge').textContent = 'viewer server unreachable';
    }
  }
  refresh();
  setInterval(refresh, 2000);
})();
