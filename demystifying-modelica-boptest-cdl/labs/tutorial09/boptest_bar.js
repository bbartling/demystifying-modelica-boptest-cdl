// Lesson 9 BOPTEST control bar for the Lesson 5 Unity WebGL viewer (served by flask_app.py).
// The look comes from twin_ui.js, shared with the Lesson 10 bar on Normal Framework.
(function () {
  TwinUi.mount({
    lesson: 'Lesson 9 · Flask bridge on this computer',
    source: 'BOPTEST via Flask',
    pageTitle: 'BOPTEST digital twin · Lesson 9',
    ids: { badge: 'bt-badge', readout: 'bt-readout' },
    controls: [
      '<select id="bt-mode"><option value="cdl">CDL thermostat</option><option value="baseline">BOPTEST baseline</option><option value="setback">Setback 16 C</option></select>',
      '<button id="bt-start" class="primary">Start peak heat day</button>',
      '<button id="bt-pause">Pause / Resume</button>',
      '<button id="bt-stop" class="danger">Stop</button>',
      '<label>Heat SP <input id="bt-sp" type="number" step="0.5" value="21"></label>',
      '<button id="bt-sp-write">Write SP</button>',
    ].join(''),
    note: 'Data: BOPTEST bestest_hydronic_heat_pump through Flask, not EnergyPlus. The house is the Lesson 1 geometry, for display only. ' +
      'Temperatures in °C (°F beside them); the Unity dashboard keeps its own °C/°F button.',
  });
  // Lesson 9 has no Normal Framework and no bench controller, so the bench card stays "not configured".
  TwinUi.setBench({ configured: false });
  TwinUi.setDelta(null, null, 'No live bench sensor configured');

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
      const tone = d.status === 'failed' ? 'bad' : d.status === 'running' ? 'ok' : d.status === 'paused' ? 'warn' : '';
      TwinUi.setBadge('bt-badge', d.status + (d.mode ? ' / ' + d.mode : ''), tone);
      const r = d.latest;
      const kpi = d.kpi ? ' | energy ' + Number(d.kpi.ener_tot).toFixed(2) + ' kWh/m2, discomfort ' + Number(d.kpi.tdis_tot).toFixed(2) + ' Kh/zone' : '';
      const zone = r ? Number(r.zone_C) : null;
      TwinUi.setTwin({ c: r ? zone : null, f: true, status: d.status === 'running' ? 'ok' : d.status === 'failed' ? 'bad' : 'warn',
        detail: r ? (d.status === 'running' ? 'live sample' : d.status + ', last sample') + ' · model time ' + r.clock : 'no sample yet' });
      TwinUi.setDelta(null, null, 'No live bench sensor configured');
      const heat = d.cdl_heating === null || d.cdl_heating === undefined ? 'CDL heat n/a' : 'CDL heat ' + (d.cdl_heating ? 'ON' : 'OFF');
      TwinUi.setSide(d.heat_sp_c === null || d.heat_sp_c === undefined ? null : Number(d.heat_sp_c), d.mode ? 'mode ' + d.mode : '',
        r ? Number(r.outdoor_C) : null, r ? 'HP ' + (Number(r.hp_power_W) / 1000).toFixed(2) + ' kW · ' + heat : heat);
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
