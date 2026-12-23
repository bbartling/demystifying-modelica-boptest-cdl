// Shared digital-twin overlay for Lesson 9 (Flask on this computer) and Lesson 10 (Normal Framework on the Pi).
// Both control bars call TwinUi.mount() so they look and behave like one app: header, status chip, controls,
// and a telemetry strip with the bench sensor, the BOPTEST twin zone temperature and their difference.
// The Lesson 5 Unity build itself is not modified; only the HTML page around its canvas is restyled here.
'use strict';

const TwinUi = (() => {
  const CSS = `
  :root { --tw-bg:#0b1220; --tw-panel:#111a2e; --tw-line:#23304a; --tw-text:#e6edf7; --tw-muted:#94a3b8;
          --tw-accent:#38bdf8; --tw-bench:#f59e0b; --tw-twin:#2dd4bf; --tw-ok:#22c55e; --tw-warn:#f59e0b; --tw-bad:#ef4444; }
  html, body { background:#0b1220 !important; }
  body { color:var(--tw-text); font-family:Inter,ui-sans-serif,system-ui,-apple-system,'Segoe UI',Roboto,sans-serif; }
  #unity-container.unity-desktop { top:calc(50% + var(--tw-top, 0px) / 2) !important; }
  #unity-footer { background:#0b1220 !important; }
  #unity-build-title { color:#cbd5e1 !important; font-family:inherit !important; font-size:14px !important; letter-spacing:.02em; }
  #twin-ui { position:fixed; top:0; left:0; right:0; z-index:9999; background:rgba(11,18,32,.97); color:var(--tw-text);
    border-bottom:1px solid var(--tw-line); box-shadow:0 6px 24px rgba(0,0,0,.35); font-size:13px; line-height:1.3; }
  #twin-ui .tw-row { display:flex; flex-wrap:wrap; align-items:center; gap:8px 10px; padding:8px 14px; }
  #twin-ui .tw-brand { display:flex; align-items:center; gap:9px; margin-right:6px; }
  #twin-ui .tw-logo { width:26px; height:26px; border-radius:7px; display:grid; place-items:center; font-weight:800; font-size:12px;
    color:#04121f; background:linear-gradient(135deg,var(--tw-accent),var(--tw-twin)); }
  #twin-ui .tw-title { font-weight:700; font-size:14px; letter-spacing:.01em; }
  #twin-ui .tw-sub { color:var(--tw-muted); font-size:11px; }
  #twin-ui .tw-chip { padding:3px 9px; border-radius:999px; font-size:11px; font-weight:600; letter-spacing:.03em;
    background:#1e293b; color:#cbd5e1; border:1px solid #334155; white-space:nowrap; }
  #twin-ui .tw-chip.src { color:#7dd3fc; border-color:#0c4a6e; background:#082f49; }
  #twin-ui .tw-controls { display:flex; flex-wrap:wrap; align-items:center; gap:6px; }
  #twin-ui button, #twin-ui select { padding:5px 10px; border:1px solid #334155; border-radius:7px; background:#16213a; color:#f1f5f9;
    cursor:pointer; font:inherit; font-size:12px; transition:background .12s,border-color .12s; }
  #twin-ui button:hover, #twin-ui select:hover { background:#1d2b4a; border-color:#475569; }
  #twin-ui button.primary { background:#0369a1; border-color:#0284c7; font-weight:600; }
  #twin-ui button.primary:hover { background:#0284c7; }
  #twin-ui button.danger { border-color:#7f1d1d; }
  #twin-ui label { font-size:12px; color:#cbd5e1; display:flex; align-items:center; gap:5px; }
  #twin-ui input[type=number] { width:58px; padding:4px 6px; border-radius:6px; border:1px solid #334155; background:#0b1220; color:#f8fafc; font:inherit; }
  #twin-ui .tw-metrics { display:grid; grid-template-columns:repeat(auto-fit,minmax(150px,1fr)); gap:8px; padding:0 14px 8px; }
  #twin-ui .tw-card { background:var(--tw-panel); border:1px solid var(--tw-line); border-radius:10px; padding:6px 10px; min-width:0; }
  #twin-ui .tw-card .k { font-size:10.5px; text-transform:uppercase; letter-spacing:.07em; color:var(--tw-muted); display:flex; gap:6px; align-items:center; }
  #twin-ui .tw-card .v { font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace; font-size:20px; font-weight:600; margin-top:1px; }
  #twin-ui .tw-card .s { font-size:11px; color:var(--tw-muted); white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
  #twin-ui .tw-card.bench { border-left:3px solid var(--tw-bench); }
  #twin-ui .tw-card.twin { border-left:3px solid var(--tw-twin); }
  #twin-ui .tw-card.delta { border-left:3px solid #a78bfa; }
  #twin-ui .tw-card.off .v { font-size:13px; color:var(--tw-muted); font-weight:500; padding:4px 0; }
  #twin-ui .dot { width:7px; height:7px; border-radius:50%; background:var(--tw-muted); display:inline-block; }
  #twin-ui .dot.ok { background:var(--tw-ok); box-shadow:0 0 6px var(--tw-ok); }
  #twin-ui .dot.warn { background:var(--tw-warn); }
  #twin-ui .dot.bad { background:var(--tw-bad); }
  #twin-ui .tw-detail { padding:0 14px 7px; font-size:11.5px; color:#cbd5e1; font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace; }
  #twin-ui .tw-note { padding:0 14px 7px; font-size:11px; color:#94a3b8; }
  @media (max-width:720px) { #twin-ui .tw-card .v { font-size:17px; } }
  `;

  const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));

  /** Restyle the page around the Unity canvas: title, footer caption, and room under the overlay. */
  function restylePage(pageTitle) {
    if (!document.getElementById('twin-ui-css')) {
      const style = document.createElement('style');
      style.id = 'twin-ui-css';
      style.textContent = CSS;
      document.head.appendChild(style);
    }
    document.title = pageTitle;
    const footer = document.getElementById('unity-build-title');
    if (footer) footer.textContent = 'BOPTEST digital twin · Lesson 1 house geometry';
  }

  function fit() {
    const ui = document.getElementById('twin-ui');
    if (ui) document.documentElement.style.setProperty('--tw-top', ui.offsetHeight + 'px');
  }

  /**
   * Build the overlay. opts: { lesson, source, pageTitle, ids: {badge, readout}, controls (HTML), note }.
   * The bench card starts as "not configured"; the page updates it with setBench().
   */
  function mount(opts) {
    restylePage(opts.pageTitle);
    const ui = document.createElement('div');
    ui.id = 'twin-ui';
    ui.innerHTML =
      '<div class="tw-row">' +
        '<div class="tw-brand"><div class="tw-logo">BT</div><div><div class="tw-title">BOPTEST digital twin</div>' +
        '<div class="tw-sub">' + esc(opts.lesson) + '</div></div></div>' +
        '<span class="tw-chip src">' + esc(opts.source) + '</span>' +
        '<span id="' + opts.ids.badge + '" class="tw-chip">idle</span>' +
        '<div class="tw-controls">' + opts.controls + '</div>' +
      '</div>' +
      '<div class="tw-metrics">' +
        '<div class="tw-card bench off" id="tw-bench"><div class="k"><span class="dot" id="tw-bench-dot"></span>Bench sensor · live zone temp</div>' +
          '<div class="v" id="tw-bench-v">No live bench sensor configured</div><div class="s" id="tw-bench-s"></div></div>' +
        '<div class="tw-card twin" id="tw-twin"><div class="k"><span class="dot" id="tw-twin-dot"></span>BOPTEST digital twin · zone temp</div>' +
          '<div class="v" id="tw-twin-v">--.- °C</div><div class="s" id="tw-twin-s"></div></div>' +
        '<div class="tw-card delta" id="tw-delta"><div class="k">Delta · bench − twin</div>' +
          '<div class="v" id="tw-delta-v">--.- K</div><div class="s" id="tw-delta-s"></div></div>' +
        '<div class="tw-card"><div class="k">Heating setpoint</div><div class="v" id="tw-sp-v">--.- °C</div><div class="s" id="tw-sp-s"></div></div>' +
        '<div class="tw-card"><div class="k">Outdoor · heat pump</div><div class="v" id="tw-out-v">--.- °C</div><div class="s" id="tw-hp-s"></div></div>' +
      '</div>' +
      '<div class="tw-detail" id="' + opts.ids.readout + '"></div>' +
      '<div class="tw-note">' + opts.note + '</div>';
    document.body.appendChild(ui);
    fit();
    if (typeof ResizeObserver !== 'undefined') new ResizeObserver(fit).observe(ui);
    window.addEventListener('resize', fit);
    return ui;
  }

  const fToC = (f) => (f - 32) * 5 / 9;
  const cToF = (c) => c * 9 / 5 + 32;
  const deg = (c) => (c === null || c === undefined || !Number.isFinite(c) ? '--.- °C' : c.toFixed(1) + ' °C');

  function dot(id, state) {
    const d = document.getElementById(id);
    if (d) d.className = 'dot' + (state ? ' ' + state : '');
  }

  /** Twin card + the small cards. twin = {c, status, detail}; status: ok | warn | bad | ''. */
  function setTwin(twin) {
    document.getElementById('tw-twin-v').textContent = deg(twin.c) + (twin.f !== undefined && twin.c !== null ? ' · ' + cToF(twin.c).toFixed(1) + ' °F' : '');
    document.getElementById('tw-twin-s').textContent = twin.detail || '';
    dot('tw-twin-dot', twin.c === null ? '' : twin.status);
  }

  /** Bench card. bench = {configured, c, f, status, detail}. */
  function setBench(bench) {
    const card = document.getElementById('tw-bench');
    const v = document.getElementById('tw-bench-v');
    if (!bench.configured) {
      card.classList.add('off');
      v.textContent = bench.detail || 'No live bench sensor configured';
      document.getElementById('tw-bench-s').textContent = '';
      dot('tw-bench-dot', '');
      return;
    }
    card.classList.toggle('off', bench.c === null);
    v.textContent = bench.c === null ? (bench.detail || 'unavailable') : deg(bench.c) + ' · ' + bench.f.toFixed(1) + ' °F';
    document.getElementById('tw-bench-s').textContent = bench.c === null ? '' : (bench.detail || '');
    dot('tw-bench-dot', bench.c === null ? 'bad' : bench.status);
  }

  /** Delta card: bench minus twin, in kelvin, only when both are usable. */
  function setDelta(benchC, twinC, note) {
    const ok = Number.isFinite(benchC) && Number.isFinite(twinC) && benchC !== null && twinC !== null;
    const d = ok ? benchC - twinC : null;
    document.getElementById('tw-delta-v').textContent = d === null ? '--.- K' : (d >= 0 ? '+' : '') + d.toFixed(2) + ' K';
    document.getElementById('tw-delta-s').textContent = d === null ? (note || '') : (note || 'bench minus twin');
  }

  function setSide(spC, spNote, outC, hpNote) {
    document.getElementById('tw-sp-v').textContent = deg(spC);
    document.getElementById('tw-sp-s').textContent = spNote || '';
    document.getElementById('tw-out-v').textContent = deg(outC);
    document.getElementById('tw-hp-s').textContent = hpNote || '';
  }

  function setBadge(id, text, status) {
    const b = document.getElementById(id);
    if (!b) return;
    b.textContent = text;
    const color = { ok: ['#052e16', '#166534', '#86efac'], warn: ['#451a03', '#92400e', '#fcd34d'], bad: ['#450a0a', '#991b1b', '#fca5a5'] }[status];
    b.style.background = color ? color[0] : '#1e293b';
    b.style.borderColor = color ? color[1] : '#334155';
    b.style.color = color ? color[2] : '#cbd5e1';
  }

  return { mount, setTwin, setBench, setDelta, setSide, setBadge, fToC, cToF, fit };
})();

if (typeof module !== 'undefined') module.exports = TwinUi;
if (typeof window !== 'undefined') window.TwinUi = TwinUi;
