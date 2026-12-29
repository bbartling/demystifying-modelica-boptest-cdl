import { createContext, useContext, useEffect, useMemo, useRef, useState } from 'react';
import { ScoreBadge } from '../ScoreBadge';
import { band, CLAIM, clock, comparable, type Change, type Forecast, type ForecastRow, type Graph, layout, lines, offsetAt, pointsOf, type Row, running, type Series, STATE, type Step, ticks, startForecast } from '../../lib/forecast';
import type { TwinServer } from '../../lib/twinServer';
import { axis, unitOfName } from '../../lib/units';
import { useUnits } from '../../lib/useUnits';
import { UnitSwitch } from '../UnitSwitch';
import { Problem, useDoc, useJob } from '../workbench/parts';
import './forecast.css';

/** Time zone of the building. */
export const Tz = createContext<string | null>(null);
export type TraceDoc = { trace_id: string; name: string; origin: string; tz: string | null; readings: number; refused: number; first_event: string | null; last_event: string | null };

function Plot({ series, index, onIndex }: { series: Series; index: number; onIndex: (i: number) => void }) {
  const tz = useContext(Tz), { mode } = useUnits();
  const box = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(800);
  useEffect(() => {
    if (!box.current) return;
    const watch = new ResizeObserver(([e]) => setWidth(Math.max(280, Math.round(e.contentRect.width))));
    watch.observe(box.current);
    return () => watch.disconnect();
  }, []);
  const rows = series.rows;
  const L = 48, R = width - 10, top = 10, mid = 210, low = 236, end = 320;
  const drawn = useMemo(() => {
    const first = Date.parse(rows[0].target), last = Date.parse(rows[rows.length - 1].target);
    const x = (t: number) => L + ((R - L) * (t - first)) / Math.max(60_000, last - first);
    const values = rows.flatMap((r) => [r.predicted, r.measured]).filter((v): v is number => v != null);
    let a = Math.min(...values), b = Math.max(...values);
    if (!values.length) [a, b] = [0, 1];
    const pad = Math.max((b - a) * 0.08, 0.05);
    const y = (v: number) => mid - ((mid - top) * (v - a + pad)) / (b - a + 2 * pad);
    const errors = rows.map((r) => (r.predicted != null && r.measured != null ? r.predicted - r.measured : null));
    const size = Math.max(...errors.map((e) => Math.abs(e ?? 0)), ...rows.map((r) => r.band ?? 0), 0.01) * 1.05;
    const ye = (v: number) => (low + end) / 2 - ((end - low) / 2) * (v / size);
    const hours: number[] = [];
    const span = last - first, every = [300e3, 900e3, 3600e3, 3 * 3600e3, 6 * 3600e3].find((s) => span / s <= width / 90) ?? 12 * 3600e3;
    const shift = offsetAt(first, tz ?? 'UTC'); // hours of the building, not of the browser
    for (let t = Math.ceil((first + shift) / every) * every - shift; t <= last; t += every) hours.push(t);
    return {
      x, y, ye, hours, yt: axis(ticks, a - pad, b + pad, series.unit, mode), et: [-size, 0, size].map((v) => { const scale = series.unit === 'degC' && mode === 'F' ? 1.8 : 1, text = Number((v * scale).toPrecision(2)); return { at: text / scale, text: String(text) }; }), errors,
      real: lines(rows.map((r) => ({ target: r.target, v: r.measured })), x, y), sim: lines(rows.map((r) => ({ target: r.target, v: r.predicted })), x, y), err: lines(rows.map((r, i) => ({ target: r.target, v: errors[i] })), x, ye),
      area: band(rows.map((r) => ({ target: r.target, low: r.band == null ? null : -r.band, high: r.band })), x, ye), first, last,
    };
  }, [rows, width, R, tz, series.unit, mode]);
  const pick = (e: React.PointerEvent<SVGSVGElement>) => {
    const r = e.currentTarget.getBoundingClientRect();
    const t = drawn.first + (((e.clientX - r.left) * (width / r.width) - L) / (R - L)) * (drawn.last - drawn.first);
    onIndex(Math.min(rows.length - 1, Math.max(0, Math.round((t - drawn.first) / 60_000))));
  };
  const at = drawn.x(Date.parse(rows[index].target));
  const name = series.origin === 'synthetic' ? 'Synthetic sensor' : 'Measured';
  return (
    <figure className="wb-box" ref={box}>
      <svg className="fc-plot" viewBox={`0 0 ${width} 344`} role="img" aria-label={`${series.point}: ${name} and prediction made one minute before, with the error below`} data-testid="fc-plot" onPointerDown={pick} onPointerMove={(e) => { if (e.buttons || e.pointerType === 'mouse') pick(e); }}>
        {drawn.yt.map((v) => <g key={v.text}><line x1={L} x2={R} y1={drawn.y(v.at)} y2={drawn.y(v.at)} stroke="var(--line)" /><text x={L - 6} y={drawn.y(v.at) + 4} textAnchor="end">{v.text}</text></g>)}
        {drawn.et.map((v, i) => <g key={i}><line x1={L} x2={R} y1={drawn.ye(v.at)} y2={drawn.ye(v.at)} stroke="var(--line)" /><text x={L - 6} y={drawn.ye(v.at) + 4} textAnchor="end">{v.text}</text></g>)}
        {drawn.hours.map((t) => <text key={t} x={drawn.x(t)} y={340} textAnchor="middle">{new Date(t + offsetAt(t, tz ?? 'UTC')).toISOString().slice(11, 16)}</text>)}
        <path d={drawn.area} fill="var(--sim)" opacity="0.22" />
        <path d={drawn.real} fill="none" stroke="var(--real)" strokeWidth="2" />
        <path d={drawn.sim} fill="none" stroke="var(--sim)" strokeWidth="2" />
        <path d={drawn.err} fill="none" stroke="var(--text)" strokeWidth="1.5" />
        {rows.map((r) => (r.gap || r.status !== 'issued' ? <rect key={r.k} x={drawn.x(Date.parse(r.target)) - 1} y={mid + 6} width={Math.max(2, (R - L) / rows.length)} height="6" fill={r.status !== 'issued' ? 'var(--warn)' : 'var(--bad)'} /> : null))}
        <text x={L} y={low - 6} className="strong">Prediction minus sensor</text>
        <line x1={at} x2={at} y1={top} y2={end} stroke="var(--text)" strokeDasharray="4 4" />
      </svg>
      <figcaption className="fc-legend">
        <span><i style={{ borderColor: 'var(--real)' }} />{name}</span><span><i style={{ borderColor: 'var(--sim)' }} />Predicted one minute before</span>
        <span><i className="fc-area" />Twice the usual error, known at that time</span><span><i className="fc-gap" />No usable reading</span>
      </figcaption>
      <input type="range" min={0} max={rows.length - 1} value={index} aria-label="Minute" aria-valuetext={clock(rows[index].target, tz)} data-testid="fc-minute" onChange={(e) => onIndex(Number(e.target.value))} />
    </figure>
  );
}

export function Schematic({ graph, loop, step, chosen, onChoose }: { graph: Graph; loop: string; step: Step | null; chosen: string; onChoose: (id: string) => void }) {
  const { num } = useUnits();
  const l = useMemo(() => layout(graph, loop), [graph, loop]);
  const drawn = useMemo(() => new Set(l.places.map((p) => p.id)), [l]);
  const rows = Math.max(1, l.places.filter((p) => p.kind === 'zone').length);
  const W = 176, H = 92, place = new Map(l.places.map((p) => [p.id, { x: 8 + p.column * W, y: 8 + p.row * H }]));
  return (
    <div className="fc-scroll" tabIndex={0} role="group" aria-label="Air system, from the model">
      <svg viewBox={`0 0 ${l.columns * W} ${rows * H + 8}`} style={{ minWidth: Math.min(l.columns * W, 900) }} data-testid="fc-schematic">
        {l.links.map(([a, b]) => { const p = place.get(a)!, q = place.get(b)!; const m = q.x - 14; return <path key={a + b} d={`M${p.x + 150} ${p.y + 38}H${m}V${q.y + 38}H${q.x}`} fill="none" stroke="var(--diagram-wire)" strokeWidth="2" />; })}
        {l.places.map((p) => {
          const { x, y } = place.get(p.id)!;
          const shown = pointsOf(graph, p.id, drawn).filter((b) => step?.predictions[b.point]).slice(0, 2);
          return (
            <g key={p.id} className="fc-node" role="button" tabIndex={0} aria-pressed={chosen === p.id} aria-label={`${p.name}, ${p.category}`} transform={`translate(${x} ${y})`}
              onClick={() => onChoose(p.id)} onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); onChoose(p.id); } }}>
              <title>{p.name}</title>
              <rect width="150" height="76" rx="8" />
              <text x="10" y="19" className="strong">{p.name.length > 21 ? `${p.name.slice(0, 20)}…` : p.name}</text>
              {shown.length ? shown.map((b, i) => <text key={b.point} x="10" y={40 + 18 * i}>{b.point.length > 11 ? `${b.point.slice(0, 10)}…` : b.point} <tspan fill="var(--sim)">{step!.status === 'issued' ? num(step!.predictions[b.point].value, b.twin_unit) : '—'}</tspan></text>) : <text x="10" y="40">{p.category}</text>}
            </g>
          );
        })}
      </svg>
    </div>
  );
}

export function Evidence({ step, series, row }: { step: Step | null; series: Series; row: Row }) {
  const tz = useContext(Tz), { num, delta } = useUnits();
  if (!step) return null;
  const p = step.predictions[series.point];
  const line = (name: string, i: Step['weather'][string]) => <tr key={name}><td>{name}</td><td>{num(i.value ?? i.used ?? null, unitOfName(name))}</td><td className="fc-left">{i.rule}</td><td>{i.point ?? '—'}</td><td>{i.event ? clock(i.event, tz) : '—'}</td><td>{!i.receipt ? '—' : i.receipt_assumed ? 'not recorded' : clock(i.receipt, tz)}</td><td>{i.age_s == null ? '—' : `${Math.round(i.age_s / 60)} min`}</td></tr>;
  return (
    <section className="wb-box" data-testid="fc-evidence">
      <h4>{clock(step.target, tz)}</h4>
      <div className="fc-facts">
        <span><b>{num(row.measured, series.unit)}</b>{series.origin === 'synthetic' ? 'synthetic sensor' : 'measured'}</span>
        <span><b>{num(p?.value, series.unit)}</b>{step.status === 'issued' ? 'predicted' : `computed, but ${step.status}`}</span>
        <span><b>{delta(row.measured != null && p?.value != null ? p.value - row.measured : null, series.unit)}</b>difference</span>
        <span><b>{num(p?.simulated, series.unit)}</b>EnergyPlus alone</span>
        <span><b>{delta(p?.correction, series.unit)}</b>correction</span>
      </div>
      {row.gap && <p className="wb-warn">{row.gap}</p>}
      {step.why.map((w) => <p className="wb-warn" key={w}>{w}</p>)}
      <details>
        <summary>What was known at {clock(step.cutoff, tz)}</summary>
        <div className="fc-scroll"><table><thead><tr><th>Input</th><th>Value</th><th className="fc-left">Why</th><th>Point</th><th>Read at</th><th>Arrived</th><th>Age</th></tr></thead>
          <tbody>{Object.entries(step.weather).map(([n, i]) => line(n, i))}{Object.entries(step.commands).map(([n, i]) => line(n, i))}</tbody></table></div>
        <small>Step {step.k}, stored before the next reading was taken. Hash <code>{step.chain.slice(0, 16)}</code></small>
      </details>
    </section>
  );
}

function Scores({ first, second }: { first: Forecast; second: Forecast | null }) {
  const tz = useContext(Tz), { spread, delta } = useUnits();
  const [part, setPart] = useState('all');
  const score = first.result?.score;
  if (!score) return null;
  const parts = [...new Set(Object.values(score).flatMap((s) => Object.keys(s.periods)))];
  return (
    <section className="wb-box">
      <div className="wb-head"><h4>Errors</h4>
        {parts.length > 1 && <label className="wb-pick">Period<select value={part} onChange={(e) => setPart(e.target.value)}>{parts.map((p) => <option key={p}>{p}</option>)}</select></label>}</div>
      <div className="fc-scroll"><table data-testid="fc-scores">
        <thead><tr><th>Point</th><th>Predicted RMSE</th><th>Nothing changes RMSE</th><th>EnergyPlus alone RMSE</th><th>Bias</th><th>Scored</th><th>Worst</th>{second && <th>Other forecast RMSE</th>}</tr></thead>
        <tbody>{Object.entries(score).map(([name, s]) => {
          const p = s.periods[part], e = p?.prediction, worst = e?.worst[0];
          const worse = e && p?.nothing_changes && e.rmse > p.nothing_changes.rmse;
          return <tr key={name}><td>{name}</td><td>{spread(e?.rmse, s.unit, 3)}{worse ? ' ▲ worse' : ''}</td><td>{spread(p?.nothing_changes?.rmse, s.unit, 3)}</td><td>{spread(p?.simulation_alone?.rmse, s.unit, 3)}</td><td>{delta(e?.bias, s.unit)}</td><td>{e?.n ?? 0} of {s.intervals}</td>
            <td>{worst ? `${delta(worst.error, s.unit)}, ${clock(worst.target, tz)}` : '—'}</td>{second && <td>{spread(second.result?.score[name]?.periods[part]?.prediction?.rmse, s.unit, 3)}</td>}</tr>;
        })}</tbody></table></div>
      <small>“Nothing changes” repeats the last reading that had arrived. A forecast that is not better than that is of no use.</small>
    </section>
  );
}

function Begin({ server, onStarted }: { server: TwinServer; onStarted: (id: string) => void }) {
  const { doc, reload } = useDoc<{ traces: TraceDoc[] }>(server, '/api/traces');
  const [trace, setTrace] = useState('');
  const [start, setStart] = useState('');
  const [minutes, setMinutes] = useState(60);
  const [lead, setLead] = useState(720);
  const [weather, setWeather] = useState('persistence');
  const { busy, failure, run } = useJob();
  const chosen = doc?.traces.find((t) => t.trace_id === trace) ?? doc?.traces.at(-1);
  const send = (file: File | undefined) => file && void run('send', async () => {
    const t = await server.request<TraceDoc>('/api/traces', { body: { text: await file.text(), name: file.name }, timeoutMs: 120000 });
    setTrace(t.trace_id);
    reload();
  });
  const usual = chosen?.first_event ? new Date(Math.ceil((Date.parse(chosen.first_event) + (lead + 10) * 60_000) / 60_000) * 60_000).toISOString() : '';
  return (
    <details className="wb-box">
      <summary data-testid="fc-new">New forecast from a recording</summary>
      <form className="wb-values wb-form" onSubmit={(e) => { e.preventDefault(); void run('start', async () => onStarted((await startForecast(server, { trace_id: chosen!.trace_id, first_issue_at: start || usual, intervals: minutes, lead_in_minutes: lead, weather })).forecast_id)); }}>
        <label>Recording (JSON lines)<input type="file" accept=".jsonl,.ndjson,.json,.txt" data-testid="fc-file" onChange={(e) => send(e.target.files?.[0])} /></label>
        {!!doc?.traces.length && <label>Stored<select value={chosen?.trace_id} onChange={(e) => setTrace(e.target.value)}>{doc.traces.map((t) => <option key={t.trace_id} value={t.trace_id}>{t.name || t.trace_id.slice(0, 8)} ({t.origin})</option>)}</select></label>}
        <label>First decision<input value={start || usual} placeholder="2026-07-15T00:00:00-06:00" onChange={(e) => setStart(e.target.value)} data-testid="fc-first" /></label>
        <label>Minutes<input type="number" min={1} max={2880} value={minutes} onChange={(e) => setMinutes(Number(e.target.value))} data-testid="fc-minutes" /></label>
        <label>Lead-in, minutes<input type="number" min={0} max={2880} value={lead} onChange={(e) => setLead(Number(e.target.value))} data-testid="fc-lead" /></label>
        <label>Weather<select value={weather} onChange={(e) => setWeather(e.target.value)}><option value="persistence">Last measured</option><option value="forecast">Weather forecast in the recording</option><option value="retrospective">Measured later (hindsight)</option><option value="weather_file">Weather file (assumed)</option></select></label>
        <button type="submit" disabled={!chosen || !!busy} data-testid="fc-start">{busy === 'start' ? 'Starting…' : busy === 'send' ? 'Reading…' : 'Start'}</button>
      </form>
      {chosen && <small>{chosen.readings} readings{chosen.refused ? `, ${chosen.refused} not usable` : ''}{chosen.first_event && chosen.last_event ? `, ${clock(chosen.first_event, chosen.tz)} to ${clock(chosen.last_event, chosen.tz)}` : ''}. The active model is used.</small>}
      <Problem failure={failure} />
    </details>
  );
}

export default function ForecastTab({ server }: { server: TwinServer }) {
  const { doc: list, error, status, reload } = useDocKept(server);
  const [id, setId] = useState('');
  const [other, setOther] = useState('');
  const chosen = list?.forecasts.find((f) => f.forecast_id === id) ?? list?.forecasts.at(-1) ?? null;
  const live = running(chosen);
  const { busy, failure, run } = useJob();
  if (status === 404) return <main className="wb fc"><p className="wb-muted">This server is older and makes no forecasts.</p></main>;
  return (
    <main className="wb fc" data-testid="forecast">
      <div className="wb-head"><div><h3>One minute ahead</h3></div><UnitSwitch />
        {!!list?.forecasts.length && <label className="wb-pick">Forecast<select value={chosen?.forecast_id} data-testid="fc-pick" onChange={(e) => setId(e.target.value)}>{[...list.forecasts].reverse().map((f) => <option key={f.forecast_id} value={f.forecast_id}>{f.title || f.forecast_id.slice(0, 8)}, {clock(f.first_issue_at, f.tz)}, {STATE[f.state]}</option>)}</select></label>}
        {(list?.forecasts.length ?? 0) > 1 && <label className="wb-pick">Compare with<select value={other} onChange={(e) => setOther(e.target.value)}><option value="">—</option>{list!.forecasts.filter((f) => f.forecast_id !== chosen?.forecast_id && f.state === 'done' && comparable(f, chosen)).map((f) => <option key={f.forecast_id} value={f.forecast_id}>{f.title || f.forecast_id.slice(0, 8)}, {CLAIM[f.claim]}</option>)}</select></label>}
      </div>
      {error && <p className="wb-warn" role="alert" data-testid="fc-lost">{list ? 'The server does not answer. What you see is the last answer. ' : ''}{error}</p>}
      {chosen && (
        <>
          <div className="fc-tags" data-testid="fc-tags">
            <span className={`fc-tag ${chosen.claim === 'causal' ? 'ok' : 'warn'}`}>{CLAIM[chosen.claim]}</span>
            {chosen.claim_condition && <span className="fc-tag warn" data-testid="fc-condition">Arrival times {chosen.availability}</span>}
            {chosen.origin === 'synthetic' && <span className="fc-tag warn">Synthetic data, no real building</span>}
            <span className={`fc-tag ${chosen.state === 'done' ? 'ok' : chosen.state === 'failed' ? 'bad' : ''}`}>{STATE[chosen.state]}{live ? ` ${chosen.steps_stored} of ${chosen.steps}` : ''}</span>
            <span className="wb-muted">Model <code>{chosen.model.sha256.slice(0, 12)}</code> weather file <code>{chosen.model.weather_sha256?.slice(0, 12) ?? 'bundled'}</code></span>
            <ScoreBadge score={chosen.reference_score} />
            {live && <button type="button" disabled={!!busy} onClick={() => void run('stop', async () => { await server.request(`/api/forecasts/${chosen.forecast_id}`, { method: 'DELETE' }); reload(); })}>Stop</button>}
            {['interrupted', 'cancelled', 'failed'].includes(chosen.state) && <button type="button" disabled={!!busy} onClick={() => void run('go on', async () => { await server.request(`/api/forecasts/${chosen.forecast_id}/resume`, { method: 'POST' }); reload(); })}>Go on</button>}
          </div>
          {chosen.error && <p className="wb-warn">{chosen.error}</p>}
          <Problem failure={failure} />
          {!live && chosen.steps_stored > 0 && <Tz.Provider value={chosen.tz}><Detail key={chosen.forecast_id + chosen.state} server={server} row={chosen} other={list!.forecasts.some((f) => f.forecast_id === other && comparable(f, chosen)) ? other : ''} /></Tz.Provider>}
        </>
      )}
      <Begin server={server} onStarted={(started) => { setId(started); reload(); }} />
    </main>
  );
}

/** The list, asked again while something runs. A lost connection keeps the last answer and says so. */
function useDocKept(server: TwinServer) {
  const [doc, setDoc] = useState<{ forecasts: ForecastRow[] } | null>(null);
  const [error, setError] = useState('');
  const [status, setStatus] = useState(0);
  const [round, setRound] = useState(0);
  useEffect(() => {
    let off = false, timer = 0;
    const look = async () => {
      let wait = 5000;
      try {
        const d = await server.request<{ forecasts: ForecastRow[] }>('/api/forecasts');
        if (off) return;
        setDoc(d);
        setError('');
        setStatus(200);
        if (d.forecasts.some(running)) wait = 1000;
      } catch (e) {
        if (off) return;
        setError((e as Error).message);
        setStatus((e as { status?: number }).status ?? 0);
      }
      timer = window.setTimeout(look, wait);
    };
    void look();
    return () => { off = true; clearTimeout(timer); };
  }, [server, round]);
  return { doc, error, status, reload: () => setRound((n) => n + 1) };
}

function Detail({ server, row, other }: { server: TwinServer; row: ForecastRow; other: string }) {
  const tz = useContext(Tz), { num } = useUnits();
  const base = `/api/forecasts/${row.forecast_id}`;
  const { doc } = useDoc<Forecast>(server, base);
  const { doc: second } = useDoc<Forecast>(server, other ? `/api/forecasts/${other}` : null);
  const { doc: graph } = useDoc<Graph>(server, `${base}/graph`);
  const { doc: changes } = useDoc<{ changes: Change[] }>(server, `${base}/commands`);
  const [point, setPoint] = useState(row.targets[0]);
  const { doc: series, error } = useDoc<Series>(server, `${base}/series?point=${encodeURIComponent(point)}`);
  const [index, setIndex] = useState(0);
  const at = Math.min(index, (series?.rows.length ?? 1) - 1);
  const minute = series?.rows[at];
  const [asked, setAsked] = useState<number | null>(null);
  useEffect(() => { if (minute) { const t = setTimeout(() => setAsked(minute.k), 120); return () => clearTimeout(t); } }, [minute]);
  const { doc: step } = useDoc<Step>(server, asked == null ? null : `${base}/steps/${asked}`);
  const known = step && series?.rows.find((r) => r.k === step.k);  // while the slider moves, the evidence stays with its own minute
  const loops = graph?.equipment.filter((e) => e.category === 'air loop') ?? [];
  const [loop, setLoop] = useState('');
  const shown = loop || loops[0]?.id || '';
  const [place, setPlace] = useState('');
  const choose = (chosen: string) => {
    setPlace(chosen);
    if (!graph) return;
    const drawn = new Set(layout(graph, shown).places.map((p) => p.id));
    const hit = pointsOf(graph, chosen, drawn).find((b) => row.targets.includes(b.point));
    if (hit) setPoint(hit.point);
  };
  const near = changes?.changes.filter((c) => !minute || c.k <= minute.k).slice(-12).reverse() ?? [];
  const unusable = doc?.bindings.filter((b) => b.status !== 'ok') ?? [];
  return (
    <>
      {graph && shown && (
        <section className="wb-box">
          {loops.length > 1 && <label className="wb-pick">Air system<select value={shown} onChange={(e) => setLoop(e.target.value)}>{loops.map((l) => <option key={l.id} value={l.id}>{l.name}</option>)}</select></label>}
          <Schematic graph={graph} loop={shown} step={step} chosen={place} onChoose={choose} />
          <small>{step && step.status !== 'issued' ? 'The forecast of the chosen minute was withheld, so it has no values.' : 'Predicted values for the chosen minute.'} Drawn from the model of this forecast.</small>
        </section>
      )}
      <label className="wb-pick">Point<select value={point} data-testid="fc-point" onChange={(e) => setPoint(e.target.value)}>{row.targets.map((t) => <option key={t}>{t}</option>)}</select></label>
      {error && <p className="wb-warn">{error}</p>}
      {series && series.rows.length > 0 && <Plot series={series} index={at} onIndex={setIndex} />}
      {series && known && <Evidence step={step} series={series} row={known} />}
      <section className="wb-box">
        <h4>Commands up to this minute</h4>
        <div className="fc-scroll"><table data-testid="fc-commands"><thead><tr><th>Actuator of the model</th><th>Since</th><th>Asked for</th><th>Used</th><th>Held</th><th className="fc-left">Why</th></tr></thead>
          <tbody>{near.map((c) => <tr key={c.twin + c.k}><td>{c.twin}</td><td>{clock(c.issue_at, tz)}</td><td>{num(c.requested, unitOfName(c.twin))}</td><td>{num(c.used, unitOfName(c.twin))}</td><td>{num(c.actuator, unitOfName(c.twin))}</td><td className="fc-left">{c.rule}</td></tr>)}</tbody></table></div>
      </section>
      {doc && <Scores first={doc} second={second} />}
      {!!unusable.length && <section className="wb-box"><h4>Points that were not used</h4><ul className="wb-findings">{unusable.map((b) => <li key={b.point} className="warning"><b>{b.point}</b> {b.why}</li>)}</ul></section>}
      {doc?.result && <small className="wb-muted" data-testid="fc-counts">{doc.result.withheld === undefined ? '' : `${doc.result.issued} minutes predicted, ${doc.result.withheld} withheld because an input was too old. `}Readings left out: {Object.entries(doc.result.excluded_readings).map(([k, n]) => `${n} ${k}`).join(', ') || 'none'}. EnergyPlus {doc.engine.version}, {doc.result.wall_s} s.</small>}
    </>
  );
}
