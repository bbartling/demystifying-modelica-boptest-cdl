import { Component, lazy, type ReactNode, Suspense, useEffect, useMemo, useRef, useState } from 'react';
import { buildBatches, floorsOf } from '../../lib/geometryModel';
import { cell, type Comparison, degrees, difference, isPack, localText, modesOf, type Pack, paint, PANELS, type Panel, ramp, type Shape, lostWords, spread, STATE_NAME, scales, verdictOf, type ZoneRow } from '../../lib/comparison';
import { lines, ticks } from '../../lib/forecast';
import { cssVar } from '../../lib/themeVars';
import type { TwinServer } from '../../lib/twinServer';
import { valueText } from '../../lib/units';
import { useUnits } from '../../lib/useUnits';
import { UnitSwitch } from '../UnitSwitch';
import { Problem, useDoc, useJob } from '../workbench/parts';
import { LiveRoom, modeTitle } from './LiveRoom';
import './compare.css';

const FourViews = lazy(() => import('./FourViews'));
const NO_DRAWING = 'The 3D views could not be started in this browser. The table below has the same values.';
const MODE = { simulation: 'Simulation only', replay: 'Replay of a recording', live: 'Live' };
type Row = { forecast_id: string; title: string; state: string; created_at: string; origin: string; targets: string[] };
type Run = { run_id: string; created_at: string; state: string };

class Guard extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() { return { failed: true }; }
  render() { return this.state.failed ? <p className="geometry-fallback" role="alert">{NO_DRAWING}</p> : this.props.children; }
}

const titleOf = (p: Panel, d: Comparison) => ({ measured: d.origin === 'synthetic' ? 'Synthetic sensor' : 'Sensor', simulated: 'EnergyPlus alone', corrected: 'Prediction', residual: 'Sensor minus prediction' })[p];

export default function Compare({ server }: { server: TwinServer }) {
  const { doc: list } = useDoc<{ forecasts: Row[] }>(server, '/api/forecasts');
  const { doc: runs } = useDoc<{ runs: Run[] } | Run[]>(server, '/api/runs');
  const { doc: live } = useDoc<{ on: boolean }>(server, '/api/live');
  const [paused, setPaused] = useState(false);
  const [picked, setPicked] = useState('');
  const [file, setFile] = useState<{ name: string; pack: Pack } | null>(null);
  const [first, setFirst] = useState(0);
  const [round, setRound] = useState(0);
  const [setup, setSetup] = useState(''); // '' is the configuration of now
  const { busy, failure, run } = useJob();
  const done = useMemo(() => (list?.forecasts ?? []).filter((f) => ['done', 'cancelled', 'interrupted'].includes(f.state)).reverse(), [list]);
  const runRows = useMemo(() => (Array.isArray(runs) ? runs : runs?.runs ?? []).slice(0, 10), [runs]);
  const source = file ? 'file' : picked || (done[0] ? `replay:${done[0].forecast_id}` : live?.on ? 'live' : runRows[0] ? `run:${runRows[0].run_id}` : '');
  const [kind, id] = [source.split(':')[0], source.slice(source.indexOf(':') + 1)];
  const path = kind === 'replay' ? `/api/forecasts/${id}/zones?first=${first}&limit=1440` : kind === 'live' ? `/api/live/zones?minutes=180${setup && `&setup=${setup}`}&r=${round}` : kind === 'run' ? `/api/runs/${id}/zones?first=${first}&limit=1440&r=${round}` : null;
  const { doc: answer, error } = useDoc<Comparison>(server, path);
  const got = answer?.id === id && answer.first === (kind === 'live' ? 0 : first) && (kind !== 'live' || (setup ? answer.setup === setup : answer.setup_is_current !== false)) ? answer : null; // never the answer to the question before
  const [kept, setKept] = useState<{ source: string; doc: Comparison } | null>(null); // while the next minute is fetched, the last answer stays
  useEffect(() => { if (got) setKept({ source, doc: got }); }, [got]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (kind !== 'live') return;
    const t = setInterval(() => setRound((n) => n + 1), 20000);
    return () => clearInterval(t);
  }, [kind]);
  const doc = file ? file.pack.comparison : got ?? (kept?.source === source ? kept.doc : null);
  const shapePath = file || !doc ? null : kind === 'replay' ? `/api/forecasts/${id}/geometry` : `/api/model/geometry?version=${encodeURIComponent(kind === 'run' ? `run:${id}` : doc.model.version_id ?? 'active')}`;
  const { doc: shape, error: noShape } = useDoc<Shape>(server, shapePath);
  const fits = file ? file.pack.geometry : shape && doc && shape.sha256 === doc.model.sha256 ? shape : null; // values are never drawn on another building

  const open = (f: File | undefined) => f && void run('open', async () => {
    const pack: unknown = JSON.parse(await f.text());
    if (!isPack(pack)) throw new Error('This is no comparison that was saved here.');
    setFile({ name: f.name, pack });
  });
  const save = () => {
    const { equipment: _, ...comparison } = doc!;
    const pack: Pack = { format: 'twin-comparison-file/v1', saved_at: new Date().toISOString(), comparison, geometry: fits! };
    const url = URL.createObjectURL(new Blob([JSON.stringify(pack)], { type: 'application/json' }));
    const a = Object.assign(document.createElement('a'), { href: url, download: `comparison-${doc!.id.slice(0, 8)}.json` });
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 10000);
  };
  return (
    <main className="wb fc cmp" data-testid="compare">
      <div className="wb-head"><div><h3>Measured and predicted, side by side</h3></div><UnitSwitch />
        <label className="wb-pick">Show<select value={file ? 'file' : source} data-testid="cmp-source" onChange={(e) => { setFile(null); setFirst(0); setSetup(''); setPicked(e.target.value); }}>
          {file && <option value="file">{file.name}</option>}
          {!source && <option value="">Nothing yet</option>}
          {done.length > 0 && <optgroup label="Replays of a recording">{done.map((f) => <option key={f.forecast_id} value={`replay:${f.forecast_id}`}>{f.title || f.created_at.slice(0, 16).replace('T', ' ')}{f.origin === 'synthetic' ? ' (synthetic)' : ''}</option>)}</optgroup>}
          {live?.on && <option value="live">Live predictions</option>}
          {runRows.length > 0 && <optgroup label="Simulation only">{runRows.map((r) => <option key={r.run_id} value={`run:${r.run_id}`}>Run {r.run_id.slice(0, 8)}</option>)}</optgroup>}
        </select></label>
        <label className="wb-pick">Open a saved comparison<input type="file" accept=".json" data-testid="cmp-file" onChange={(e) => { open(e.target.files?.[0]); e.target.value = ''; }} /></label>
        <button type="button" disabled={!doc || !fits || !!file} onClick={save} data-testid="cmp-save">Save for offline use</button>
      </div>
      <Problem failure={failure} />
      <LiveRoom server={server} onPaused={setPaused} />
      {(error || noShape) && !file && <p className="wb-warn" role="alert">{doc ? 'What you see is the last answer. ' : ''}{error || noShape}</p>}
      {!source && list && <p className="wb-muted">There is nothing to compare yet. Make a forecast from a recording on the Forecast page, or start a run.</p>}
      {busy === 'open' && <p role="status">Reading the file…</p>}
      {doc && (
        <>
          <p className={`cmp-mode ${file || (paused && doc.mode === 'live') ? 'file' : doc.mode}`} data-testid="cmp-mode"><b>{file ? 'Saved file, read only' : modeTitle(MODE[doc.mode], doc.mode === 'live', paused)}</b> <span>{file ? `${MODE[doc.mode]}, saved ${file.pack.saved_at.slice(0, 16).replace('T', ' ')} UTC. ` : ''}{doc.mode_text}.{doc.origin === 'synthetic' ? ' The sensors are synthetic. No real building is shown.' : ''}{doc.claim === 'retrospective' ? ' The weather was measured later, so this is no forecast.' : doc.claim === 'conditional' ? ' The weather is assumed, so this is no forecast.' : ''}</span></p>
          {verdictOf(doc) && <p className="wb-warn" role="status" data-testid="cmp-verdict">{verdictOf(doc)}</p>}
          {!!doc.other_setups?.length && !file && <p className="wb-muted" data-testid="cmp-setups">{setup ? <>These are predictions of an earlier configuration. <button type="button" onClick={() => setSetup('')}>Back to now</button></> : <>Earlier minutes belong to another model, weather file, list of points or options and are not mixed in. {doc.other_setups.filter((o) => o.setup).map((o) => <button key={o.setup} type="button" onClick={() => setSetup(o.setup!)}>{o.minutes} minutes until {o.last_target.slice(0, 16).replace('T', ' ')} UTC</button>)}</>}</p>}
          {doc.total > 1440 && <div className="wb-values"><button type="button" disabled={!first} onClick={() => setFirst(Math.max(0, first - 1440))}>Earlier</button><span>Minutes {doc.first + 1} to {doc.first + doc.minutes.length} of {doc.total}</span><button type="button" disabled={first + 1440 >= doc.total} onClick={() => setFirst(first + 1440)}>Later</button></div>}
          {doc.minutes.length ? <Sides key={`${source}${first}${setup}`} doc={doc} shape={fits} server={file || doc.mode === 'simulation' ? null : server} path={kind === 'live' ? `/api/live/zones?minutes=180${setup && `&setup=${setup}`}` : `/api/forecasts/${id}/zones?first=${first}&limit=1440`} follow={!file && !setup && doc.mode === 'live'} /> : <p className="wb-muted">It has no minute yet.</p>}
        </>
      )}
    </main>
  );
}

function Sides({ doc, shape, server, path, follow }: { doc: Comparison; shape: Shape | null; server: TwinServer | null; path: string; follow: boolean }) {
  const { mode } = useUnits();
  const last = doc.minutes.length - 1;
  const [at, setAt] = useState(follow ? last : 0);
  const [held, setHeld] = useState(!follow);
  const i = held ? Math.min(at, last) : last;
  const [zone, setZone] = useState<string>(doc.zones.find((z) => z.sensor === 'ok')?.id ?? doc.zones[0]?.id ?? '');
  const [part, setPart] = useState('all');
  const [playing, setPlaying] = useState(false);
  const floors = useMemo(() => (shape ? floorsOf(shape) : []), [shape]);
  const [floor, setFloor] = useState<number | null>(null);
  const [whole, setWhole] = useState(false);
  const level = whole ? null : floor ?? shape?.zones.find((g) => g.name.toLowerCase() === doc.zones.find((z) => z.id === zone)?.name.toLowerCase())?.floor ?? floors[0]?.floor ?? null;
  const batches = useMemo(() => (shape ? buildBatches(shape, level) : []), [shape, level]);
  const s = useMemo(() => scales(doc.zones), [doc]);
  const byName = useMemo(() => new Map(doc.zones.map((z) => [z.name.toLowerCase(), z])), [doc]);
  const painted = useMemo(() => Object.fromEntries(PANELS.map((p) => [p, (shape?.zones ?? []).map((g) => { const z = byName.get(g.name.toLowerCase()); return z ? paint(cell(z, i, p), p, s) : { color: '#8d949c', pattern: 6 }; })])) as Record<Panel, ReturnType<typeof paint>[]>, [shape, byName, i, s]);
  const [lost, setLost] = useState(false);
  const chosen = doc.zones.find((z) => z.id === zone) ?? null;
  const index = shape?.zones.findIndex((g) => g.name.toLowerCase() === chosen?.name.toLowerCase()) ?? -1;
  useEffect(() => {
    if (!playing) return;
    const t = setInterval(() => setAt((n) => { if (n >= last) { setPlaying(false); return last; } return n + 1; }), 150);
    return () => clearInterval(t);
  }, [playing, last]);
  const go = (n: number) => { setHeld(true); setPlaying(false); setAt(n); };
  const minute = doc.minutes[i];
  const pickZone = (id: string) => {
    setZone(id);
    const g = shape?.zones.find((x) => x.name.toLowerCase() === doc.zones.find((z) => z.id === id)?.name.toLowerCase());
    if (g && !whole) setFloor(g.floor);
  };
  const states = [...new Set(doc.zones.flatMap((z) => PANELS.map((p) => cell(z, i, p).state)))].filter((x) => x !== 'ok');
  const show = (z: ZoneRow, p: Panel) => { const c = cell(z, i, p); return p === 'residual' ? difference(c.value, mode) : degrees(c.value, mode); };
  const modes = modesOf(doc.zones);
  return (
    <>
      <div className="cmp-time">
        <button type="button" onClick={() => { if (i >= last) setAt(0); setHeld(true); setPlaying((p) => !p); }} data-testid="cmp-play">{playing ? 'Pause' : 'Play'}</button>
        <input type="range" min={0} max={last} value={i} aria-label="Minute" aria-valuetext={localText(minute.local)} data-testid="cmp-minute" onChange={(e) => go(Number(e.target.value))} />
        <b data-testid="cmp-clock">{localText(minute.local)}</b>
        {follow && held && <button type="button" onClick={() => setHeld(false)}>Newest minute</button>}
      </div>
      <section className="cmp-stage" role="group" aria-label="The same building four times, with one camera. The table below has the same values.">
        {!shape ? <p className="geometry-fallback" role="status">Reading the shape of this model…</p> : lost || !batches.length ? <p className="geometry-fallback" role="alert">{batches.length ? NO_DRAWING : 'This model has no surfaces that can be drawn.'}</p>
          : <Guard><Suspense fallback={null}><FourViews batches={batches} shape={`${shape.geometry_id} ${level}`} paint={painted} zone={index} line={cssVar('--muted', '#5a6675')} mark={cssVar('--text', '#111111')} onPick={(n) => { const z = byName.get(shape.zones[n]?.name.toLowerCase()); if (z) setZone(z.id); }} onLost={() => setLost(true)} /></Suspense></Guard>}
        {PANELS.map((p) => <div key={p} className={`cmp-name ${p}`} data-testid={`cmp-${p}`}><b>{titleOf(p, doc)}</b>{chosen && <span>{chosen.name}: {show(chosen, p)}{cell(chosen, i, p).state !== 'ok' && ` · ${STATE_NAME[cell(chosen, i, p).state]}`}</span>}</div>)}
      </section>
      <div className="cmp-legend">
        <Scale panel="measured" colors={ramp('measured', s)} low={degrees(s.temperature[0], mode)} high={degrees(s.temperature[1], mode)} text="Temperature, the same in three views" />
        <Scale panel="residual" colors={ramp('residual', s)} low={difference(-s.residual, mode, 1)} high={difference(s.residual, mode, 1)} text="Red: warmer than predicted. Blue: colder" />
        {floors.length > 1 && <label className="wb-pick">Floor<select value={whole ? 'all' : String(level)} data-testid="cmp-floor" onChange={(e) => { setWhole(e.target.value === 'all'); if (e.target.value !== 'all') setFloor(Number(e.target.value)); }}>{floors.map((f) => <option key={f.floor} value={f.floor}>At {f.height.toFixed(1)} m</option>)}<option value="all">Whole building</option></select></label>}
      </div>
      {states.length > 0 && <ul className="cmp-states" aria-label="Marks in this minute">{states.map((x) => <li key={x}><i className={`cmp-mark ${x}`} />{STATE_NAME[x]}</li>)}</ul>}
      {chosen && <Trend z={chosen} doc={doc} i={i} onMinute={go} />}
      {chosen && server && <Parts server={server} path={path} zone={chosen} i={i} />}
      <section className="wb-box">
        <div className="wb-head"><h4>Every zone at {localText(minute.local)}</h4>
          {modes.length > 1 && <label className="wb-pick">Errors while the model is<select value={part} data-testid="cmp-part" onChange={(e) => setPart(e.target.value)}><option value="all">in any mode</option>{modes.map((m) => <option key={m} value={m}>{MODE_NAME[m] ?? m}</option>)}</select></label>}</div>
        <div className="fc-scroll"><table data-testid="cmp-table">
          <thead><tr><th>Zone</th><th>{titleOf('measured', doc)}</th><th className="fc-left">State</th><th>EnergyPlus alone</th><th>Prediction</th><th>Difference</th><th>Bias</th><th>RMSE</th><th>RMSE of EnergyPlus alone</th><th>Compared</th></tr></thead>
          <tbody>{doc.zones.map((z) => {
            const c = cell(z, i, 'measured'), e = part === 'all' ? z.score?.all : z.score?.modes[part];
            return <tr key={z.id} aria-selected={z.id === zone} className={z.id === zone ? 'on' : ''}><td><button type="button" className="cmp-zone" onClick={() => pickZone(z.id)}>{z.name}</button></td><td>{show(z, 'measured')}</td>
              <td className="fc-left" title={z.why ?? doc.states[c.state as keyof typeof doc.states]}>{STATE_NAME[c.state]}{c.state === 'stale' && z.age_s[i] != null ? `, ${Math.round(z.age_s[i]! / 60)} min` : ''}{z.corrected_later.includes(minute.k) ? ', corrected later' : z.late.includes(minute.k) ? ', came late' : ''}</td>
              <td>{show(z, 'simulated')}</td><td>{show(z, 'corrected')}</td><td>{show(z, 'residual')}</td>
              <td>{difference(e?.corrected?.bias, mode)}</td><td>{spread(e?.corrected?.rmse, mode)}</td><td>{spread(e?.simulated?.rmse, mode)}</td><td title={lostWords(e, doc)}>{e ? `${e.scored} of ${e.minutes} min` : '—'}</td></tr>;
          })}</tbody></table></div>
        {chosen?.score && chosen.not_scored?.[i] && <p data-testid="cmp-lost">This minute is in no score of {chosen.name}: {doc.policy?.not_scored[chosen.not_scored[i]] ?? chosen.not_scored[i]}.</p>}
        {chosen?.score && lostWords(chosen.score.all, doc) && <p data-testid="cmp-reasons">{chosen.name}, not compared: {lostWords(chosen.score.all, doc)}.</p>}
        <small>{doc.warning}{doc.policy ? ` ${doc.policy.alignment}. ${doc.policy.revision}.` : ''}</small>
      </section>
    </>
  );
}

const MODE_NAME: Record<string, string> = { heating: 'heating', cooling: 'cooling', free: 'doing neither', turning: 'changing its mode', 'too warm': 'cooling and too warm', '?': 'without known setpoints' };

function Scale({ panel, colors, low, high, text }: { panel: string; colors: string[]; low: string; high: string; text: string }) {
  return <div className="cmp-scale" data-testid={`cmp-scale-${panel}`}><span>{low}</span><i style={{ background: `linear-gradient(90deg, ${colors.join(', ')})` }} /><span>{high}</span><small>{text}</small></div>;
}

function Trend({ z, doc, i, onMinute }: { z: ZoneRow; doc: Comparison; i: number; onMinute: (i: number) => void }) {
  const { mode } = useUnits();
  const box = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(800);
  useEffect(() => {
    if (!box.current) return;
    const watch = new ResizeObserver(([e]) => setWidth(Math.max(280, Math.round(e.contentRect.width))));
    watch.observe(box.current);
    return () => watch.disconnect();
  }, []);
  const L = 56, R = width - 10, top = 10, mid = 190, low = 220, end = 296;
  const d = useMemo(() => {
    const at = doc.minutes.map((m) => m.target), f = mode === 'F';
    const deg = (v: number | null) => (v == null ? null : f ? v * 1.8 + 32 : v), dif = (v: number | null) => (v == null ? null : f ? v * 1.8 : v);
    const real = z.measured.map((v, n) => (z.state[n] === 'ok' ? deg(v) : null)), sim = z.simulated.map(deg), cor = z.corrected.map(deg), res = z.residual.map(dif);
    const all = [...real, ...sim, ...cor].filter((v): v is number => v != null);
    const a = all.length ? Math.min(...all) - 0.1 : 0, b = all.length ? Math.max(...all) + 0.1 : 1, most = Math.max(0.05, ...res.map((v) => Math.abs(v ?? 0)));
    const t0 = Date.parse(at[0]), t1 = Math.max(t0 + 60_000, Date.parse(at[at.length - 1]));
    const x = (t: number) => L + ((R - L) * (t - t0)) / (t1 - t0), y = (v: number) => mid - ((mid - top) * (v - a)) / (b - a), ye = (v: number) => (low + end) / 2 - ((end - low) / 2) * (v / most);
    const path = (v: (number | null)[], yy: (v: number) => number) => lines(v.map((q, n) => ({ target: at[n], v: q })), x, yy);
    const every = Math.max(1, Math.ceil(at.length / Math.max(2, Math.floor(width / 110))));
    return { x, y, ye, most, real: path(real, y), sim: path(sim, y), cor: path(cor, y), res: path(res, ye), yt: ticks(a, b), t0, t1, hours: doc.minutes.filter((_, n) => n % every === 0) };
  }, [z, doc, width, R, mode]);
  const pick = (e: React.PointerEvent<SVGSVGElement>) => {
    const r = e.currentTarget.getBoundingClientRect(), t = d.t0 + (((e.clientX - r.left) * (width / r.width) - L) / (R - L)) * (d.t1 - d.t0);
    let best = 0;
    doc.minutes.forEach((m, n) => { if (Math.abs(Date.parse(m.target) - t) < Math.abs(Date.parse(doc.minutes[best].target) - t)) best = n; });
    onMinute(best);
  };
  const now = d.x(Date.parse(doc.minutes[i].target)), sensor = titleOf('measured', doc);
  return (
    <figure className="wb-box" ref={box} data-testid="cmp-trend">
      <h4>{z.name}</h4>
      {z.why && <p className="wb-warn">{z.why}</p>}
      <svg className="fc-plot" viewBox={`0 0 ${width} 316`} role="img" aria-label={`${z.name}: ${sensor}, EnergyPlus alone and prediction, with sensor minus prediction below. The table has the values of the chosen minute.`} onPointerDown={pick} onPointerMove={(e) => e.buttons && pick(e)}>
        {d.yt.map((v) => <g key={v}><line x1={L} x2={R} y1={d.y(v)} y2={d.y(v)} stroke="var(--line)" /><text x={L - 6} y={d.y(v) + 4} textAnchor="end">{v} °{mode}</text></g>)}
        {[-d.most, 0, d.most].map((v) => <g key={v}><line x1={L} x2={R} y1={d.ye(v)} y2={d.ye(v)} stroke="var(--line)" /><text x={L - 6} y={d.ye(v) + 4} textAnchor="end">{v > 0 ? '+' : ''}{v.toFixed(1)}</text></g>)}
        {d.hours.map((m, n) => <text key={m.k} x={d.x(Date.parse(m.target))} y={312} textAnchor={n ? 'middle' : 'start'}>{m.local.slice(11, 16)}</text>)}
        <path d={d.sim} fill="none" stroke="var(--muted)" strokeWidth="2" strokeDasharray="5 4" />
        <path d={d.real} fill="none" stroke="var(--real)" strokeWidth="2" />
        <path d={d.cor} fill="none" stroke="var(--sim)" strokeWidth="2" />
        <path d={d.res} fill="none" stroke="var(--text)" strokeWidth="1.5" />
        {z.state.map((s, n) => (s !== 'ok' && z.sensor === 'ok' ? <rect key={n} x={d.x(Date.parse(doc.minutes[n].target)) - 1} y={mid + 6} width={Math.max(2, (R - L) / doc.minutes.length)} height="6" fill="var(--bad)"><title>{STATE_NAME[s]}</title></rect> : null))}
        <text x={L} y={low - 6} className="strong">Sensor minus prediction, {mode === 'F' ? '°F' : 'K'}</text>
        <line x1={now} x2={now} y1={top} y2={end} stroke="var(--text)" strokeDasharray="4 4" />
      </svg>
      <figcaption className="fc-legend">
        {doc.mode !== 'simulation' && <><span><i style={{ borderColor: 'var(--real)' }} />{sensor}</span><span><i style={{ borderColor: 'var(--sim)' }} />Prediction, made one minute before</span></>}
        <span><i style={{ borderColor: 'var(--muted)', borderTopStyle: 'dashed' }} />EnergyPlus alone</span>{doc.mode !== 'simulation' && <span><i className="fc-gap" />No ordinary reading</span>}
      </figcaption>
    </figure>
  );
}

/** What a controller asked for is one thing; what the equipment did is another. */
function Parts({ server, path, zone, i }: { server: TwinServer; path: string; zone: ZoneRow; i: number }) {
  const { mode } = useUnits();
  const { doc } = useDoc<Comparison>(server, zone.sensor === 'unmapped' ? null : `${path}&zone=${encodeURIComponent(zone.id)}`);
  const e = doc?.equipment;
  if (!e || !e.commands.length && !e.responses.length) return null;
  const v = (x: number | null | undefined, unit: string | null) => (x == null ? '—' : valueText(x, unit, mode));
  return (
    <section className="cmp-two" data-testid="cmp-equipment">
      <div className="wb-box"><h4>What the controls asked for</h4><div className="fc-scroll"><table><thead><tr><th>Command</th><th>Asked for</th><th>Given to the model</th></tr></thead>
        <tbody>{e.commands.map((c) => <tr key={c.point}><td>{c.point}</td><td>{v(c.requested[i], c.unit)}</td><td>{v(c.used_by_model[i], c.unit)}</td></tr>)}</tbody></table></div>{!e.commands.length && <small>The recording has no command for this zone.</small>}</div>
      <div className="wb-box"><h4>What the equipment did</h4><div className="fc-scroll"><table><thead><tr><th>Reading</th><th>Measured</th><th>EnergyPlus alone</th></tr></thead>
        <tbody>{e.responses.map((c) => <tr key={c.point}><td>{c.point}</td><td>{v(c.measured[i], c.unit)}</td><td>{v(c.simulated[i], c.unit)}</td></tr>)}</tbody></table></div>{!e.responses.length && <small>The recording has no reading of its equipment, so nothing shows whether it followed.</small>}</div>
    </section>
  );
}
