import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { CLAIM, type Change, clock, type ForecastRow, type Graph, layout, running, type Series, STATE, type Step } from '../../lib/forecast';
import { type Address, ageOf, expiredOf, firstPlace, HOME, knows, type Link, loopOf, nameOf, type Place, placeOf, readAddress, targetsOf, VIEWS, type ViewName, walked, writeAddress, zoneOf } from '../../lib/operator';
import type { TwinServer } from '../../lib/twinServer';
import { useIdentity } from '../../lib/useIdentity';
import { UnitSwitch } from '../UnitSwitch';
import { Evidence, Schematic, type TraceDoc, Tz } from '../forecast/Forecast';
import { ModelGeometry } from '../geometry/ModelGeometry';
import { ScoreBadge } from '../ScoreBadge';
import '../workbench/workbench.css';
import { Alerts, type Event } from './Alerts';
import { Calibrate } from './Calibrate';
import { FirstSteps, type Goto } from './FirstSteps';
import { MinuteChart, MinuteTable } from './MinuteChart';
import { PlaceCard } from './PlaceCard';
import { type Kept, useKept, useLink } from './useKept';
import './operator.css';

const TITLE: Record<ViewName, string> = { watch: 'Watch', steps: 'First steps', calibrate: 'Calibrate' };

/** The state of the page lives in its address, so a reload or a link that was passed on opens the same forecast, minute and object. */
function useAddress() {
  const [address, setAddress] = useState<Address>(() => readAddress(location.hash) ?? HOME);
  useEffect(() => {
    const read = () => { const a = readAddress(location.hash); if (a) setAddress(a); };
    window.addEventListener('popstate', read);
    window.addEventListener('hashchange', read);
    return () => { window.removeEventListener('popstate', read); window.removeEventListener('hashchange', read); };
  }, []);
  const latest = useRef(address);
  latest.current = address;
  const later = useRef(0);
  /** step: a place in the history of the browser. Without it only the address changes, and not more often than a browser allows. */
  const go = useCallback((change: Partial<Address>, step = false) => {
    const next = { ...latest.current, ...change };
    latest.current = next;
    setAddress(next);
    clearTimeout(later.current);
    if (step) history.pushState(null, '', writeAddress(next));
    else later.current = window.setTimeout(() => history.replaceState(null, '', writeAddress(latest.current)), 200);
  }, []);
  useEffect(() => () => clearTimeout(later.current), []);
  return { address, go };
}

function useNow(every: number) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => { const t = setInterval(() => setNow(Date.now()), every); return () => clearInterval(t); }, [every]);
  return now;
}

/** While the next minute of the same thing is read, the last one stays. It says itself which minute it is about. */
function useHeld<T>(kept: Kept<T>, owner: string): { doc: T | null; waiting: boolean } {
  const held = useRef<{ owner: string; doc: T } | null>(null);
  if (kept.doc) held.current = { owner, doc: kept.doc };
  return { doc: kept.doc ?? (kept.loading && held.current?.owner === owner ? held.current.doc : null), waiting: kept.loading };
}

export default function Operator({ server, onOpen }: { server: TwinServer; onOpen: (page: 'import' | 'history' | 'forecast') => void }) {
  const { address, go } = useAddress();
  const { link, list, round, load } = useLink(server);
  const asked = list?.find((f) => f.forecast_id === address.forecast) ?? null;
  const gone = !!list && !!address.forecast && !asked;
  const row = asked ?? (gone ? null : list?.at(-1) ?? null);
  // The one that is looked at stays, also when a newer one is started meanwhile.
  const pin = !address.forecast && address.view === 'watch' ? row?.forecast_id : undefined;
  useEffect(() => { if (pin) go({ forecast: pin }); }, [pin, go]);
  const goto = (page: Goto['page']) => (page === 'watch' || page === 'calibrate' ? go({ view: page }, true) : onOpen(page));
  const pick = (id: string) => go({ ...HOME, forecast: id }, true);
  return (
    <main className="wb fc op" data-testid="operator" data-link={link.state}>
      <Head server={server} link={link} list={list} row={row} round={round} view={address.view} onView={(view) => go({ view }, true)} onPick={pick} onLoad={load} />
      {link.state === 'refused' ? null : address.view === 'steps' ? <FirstSteps server={server} round={String(round)} forecasts={list ?? []} onGoto={goto} />
        : address.view === 'calibrate' ? <Calibrate server={server} round={String(round)} onImport={() => onOpen('import')} />
          : !list ? (link.state === 'lost' ? null : <p className="wb-muted" role="status">Asking the server…</p>)
            : gone ? <p className="wb-warn" data-testid="op-gone">The forecast of this address is not on this server. Choose another one above.</p>
              : !row ? <div className="wb-box" data-testid="op-empty"><h4>No forecast yet</h4><p>This page follows one recorded day of a building, minute by minute. It needs a model and a recording.</p><button type="button" onClick={() => go({ view: 'steps' }, true)}>Show the first steps</button></div>
                : <Watch key={row.forecast_id} server={server} row={row} list={list} round={`${round} ${row.state}`} address={address} go={go} />}
    </main>
  );
}

type HeadProps = { server: TwinServer; link: Link; list: ForecastRow[] | null; row: ForecastRow | null; round: number; view: ViewName; onView: (v: ViewName) => void; onPick: (id: string) => void; onLoad: () => void };
function Head({ server, link, list, row, round, view, onView, onPick, onLoad }: HeadProps) {
  const now = useNow(5000);
  const { identity } = useIdentity(server, null, 10000);
  const { doc: graph } = useKept<Graph>(server, row ? `/api/forecasts/${row.forecast_id}/graph` : null, round);
  const { doc: traces } = useKept<{ traces: TraceDoc[] }>(server, row ? '/api/traces' : null, `${round} ${row?.trace_id}`);
  const trace = traces?.traces.find((t) => t.trace_id === row?.trace_id);
  const other = link.state === 'ok' && row && identity && identity.sha256 !== row.model.sha256;
  const at = link.at === null ? '' : new Date(link.at).toLocaleTimeString('en-GB');
  return (
    <header className="op-head">
      <div className="wb-head">
        <nav className="seg" aria-label="Parts of this page">{VIEWS.map((v) => <button key={v} type="button" aria-pressed={view === v} data-testid={`op-view-${v}`} onClick={() => onView(v)}>{TITLE[v]}</button>)}</nav>
        {view === 'watch' && <UnitSwitch />}
        {!!list?.length && view === 'watch' && <label className="wb-pick op-which">Forecast<select value={row?.forecast_id ?? ''} data-testid="op-forecast" onChange={(e) => onPick(e.target.value)}>{!row && <option value="">Choose one</option>}{[...list].reverse().map((f) => <option key={f.forecast_id} value={f.forecast_id}>{f.title || f.forecast_id.slice(0, 8)}, {clock(f.first_issue_at, f.tz)}, {STATE[f.state]}</option>)}</select></label>}
      </div>
      {link.state === 'lost' && <div className="op-alert" role="alert" data-testid="op-lost"><b>No connection.</b> {link.at === null ? 'Nothing has been read yet.' : `What you see was read at ${at}, ${ageOf(new Date(link.at).toISOString(), now)}. It does not change until the server answers and you ask for new values.`} <small>{link.error}. Trying again every five seconds.</small></div>}
      {link.state === 'back' && <div className="op-alert ok" role="status" data-testid="op-back"><b>The server answers again.</b> It may have been restarted. What you see is still from {at}, {ageOf(new Date(link.at!).toISOString(), now)}. <button type="button" onClick={onLoad} data-testid="op-load">Load the values of now</button></div>}
      {link.state === 'refused' && <div className="op-alert" role="alert" data-testid="op-refused"><b>The server refuses to answer.</b> {link.error}. Nothing that was read before is shown. Enter an access token under ⚙.</div>}
      {row && view === 'watch' && (
        <dl className="op-facts" data-testid="op-facts" data-stale={link.state !== 'ok'}>
          <div><dt>Building</dt><dd>{graph ? graph.building || 'has no name in the model' : '…'}</dd></div>
          <div><dt>Model</dt><dd><code>{row.model.sha256.slice(0, 12)}</code>{row.model.revision == null ? '' : `, revision ${row.model.revision}`}</dd></div>
          <div><dt>Score of this model</dt><dd><ScoreBadge score={row.reference_score} /></dd></div>
          <div><dt>Forecast</dt><dd><span className={`fc-tag ${row.claim === 'causal' ? 'ok' : 'warn'}`}>{CLAIM[row.claim]}</span> {STATE[row.state]}{running(row) ? ` ${row.steps_stored} of ${row.steps}` : ''}{row.claim_condition ? `, arrival times ${row.availability}` : ''}</dd></div>
          <div><dt>Readings</dt><dd><span className="fc-tag warn">{row.origin === 'synthetic' ? 'Made data, no real building' : 'Measured, a recording'}</span></dd></div>
          <div><dt>Newest reading</dt><dd data-testid="op-newest">{trace ? (trace.last_event ? `${clock(trace.last_event, row.tz)}, ${ageOf(trace.last_event, now)}` : 'none') : '…'}</dd></div>
          <div><dt>Connection</dt><dd>{link.state === 'ok' ? '● connected' : link.state === 'back' ? '◐ back, old values' : '○ none'}</dd></div>
        </dl>
      )}
      {other && view === 'watch' && <p className="wb-warn" data-testid="op-other-model">The server simulates another model now, <code>{identity.sha256.slice(0, 12)}</code>. Everything on this page is about the model of the forecast.</p>}
    </header>
  );
}

/** A withheld forecast was not given to anybody, so it is no line of the picture either. */
const shownSeries = (s: Series | null) => s && { ...s, rows: s.rows.map((r) => (r.status === 'issued' ? r : { ...r, predicted: null })) };

function Watch({ server, row, list, round, address, go }: { server: TwinServer; row: ForecastRow; list: ForecastRow[]; round: string; address: Address; go: (change: Partial<Address>, step?: boolean) => void }) {
  const base = `/api/forecasts/${row.forecast_id}`, tz = row.tz;
  const [turn, setTurn] = useState(0); // asked for by hand while a forecast runs
  const again = `${round} ${turn}`;
  const graphed = useKept<Graph>(server, `${base}/graph`, round), graph = graphed.doc;
  const { doc: changes } = useKept<{ changes: Change[] }>(server, `${base}/commands`, again);
  const known = graph && address.object ? knows(graph, address.object) : true;
  const object = graph ? (address.object && known ? address.object : firstPlace(graph)) : address.object;
  const [trail, setTrail] = useState<string[]>([]);
  useEffect(() => { if (object) setTrail((t) => walked(t, object)); }, [object]);
  const points = useMemo(() => (graph ? targetsOf(graph, object, row.targets) : []), [graph, object, row.targets]);
  const point = points.find((b) => b.point === address.point)?.point ?? points[0]?.point ?? '';
  const spare = point || row.targets[0]; // an object without a sensor still needs the minutes of the forecast
  const minutes = useKept<Series>(server, spare ? `${base}/series?point=${encodeURIComponent(spare)}` : null, again), series = useMemo(() => shownSeries(minutes.doc), [minutes.doc]);
  const rows = series?.rows ?? [], found = address.minute === null ? -1 : rows.findIndex((r) => r.k === address.minute);
  const index = found >= 0 ? found : rows.length - 1, k = rows[index]?.k ?? null;
  const [settled, setSettled] = useState<number | null>(null);
  useEffect(() => { if (k === null) return; const t = setTimeout(() => setSettled(k), 120); return () => clearTimeout(t); }, [k]);
  const { doc: step } = useHeld(useKept<Step>(server, settled === null ? null : `${base}/steps/${settled}`, round), base);
  const placed = useKept<Place>(server, settled === null || !object ? null : `${base}/equipment/${encodeURIComponent(object)}?k=${settled}`, round);
  const { doc: place, waiting } = useHeld(placed, `${base} ${object}`);

  const toMinute = (i: number) => rows[i] && go({ minute: rows[i].k });
  const visit = (id: string) => go({ object: id, point: '', minute: k }, true);
  const title = useRef<HTMLHeadingElement>(null);
  // The button that was pressed is gone with the next place, so the focus goes to its name.
  const stepTo = (id: string) => { visit(id); title.current?.focus(); };
  const air = useRef<HTMLElement>(null);
  useEffect(() => {
    const node = air.current?.querySelector('[data-testid="fc-schematic"] [aria-pressed="true"]'), scroller = node?.closest('.fc-scroll');
    if (!scroller || !node) return;
    const a = scroller.getBoundingClientRect(), b = node.getBoundingClientRect();
    if (b.left < a.left || b.right > a.right) scroller.scrollLeft += b.left - a.left - (a.width - b.width) / 2;
  });
  // The minutes of the object of an alert may still be on their way when they are asked for.
  const wanted = useRef(false);
  const showMinute = () => {
    const slider = document.querySelector<HTMLElement>('[data-testid="op-minute"]');
    wanted.current = !slider;
    if (!slider) return;
    slider.focus({ preventScroll: true });
    slider.closest('section')?.scrollIntoView({ block: 'start' });
  };
  useEffect(() => { if (wanted.current) showMinute(); });
  const onAlert = (e: Event | null) => go(e ? { alert: e.id, minute: e.alarm_minute, object: e.links.zones.length === 1 ? e.links.zones[0] : e.links.equipment[0] ?? object, point: e.point.split(', ')[0] } : { alert: '' }, true);
  const loop = graph ? loopOf(graph, object) : '';
  const drawn = useMemo(() => new Set(graph && loop ? layout(graph, loop).places.map((p) => p.id) : []), [graph, loop]);
  const shown = graph ? placeOf(graph, object, drawn) : '', zone = graph ? zoneOf(graph, object) : '';
  const zones = points.find((b) => b.point === point)?.zones ?? [];
  const expired = useMemo(() => (graph && changes ? expiredOf(changes.changes, graph.bindings, zone ? [zone] : zones, row.steps - 1) : []), [graph, changes, zone, zones.join(), row.steps]); // eslint-disable-line react-hooks/exhaustive-deps
  const shownMinute = step && rows.find((r) => r.k === step.k), before = trail[trail.indexOf(object) - 1];
  return (
    <Tz.Provider value={tz}>
      {running(row) && <p className="wb-warn" role="status" data-testid="op-running">This forecast is still {row.state === 'queued' ? 'waiting' : 'running'}: {row.steps_stored} of {row.steps} minutes. {series && !rows.length ? 'It still runs up to the first prediction. ' : ''}The page shows what was stored when it was read. <button type="button" onClick={() => setTurn((n) => n + 1)}>Read again</button></p>}
      {['failed', 'interrupted', 'cancelled'].includes(row.state) && <p className="wb-warn">This forecast is {STATE[row.state].toLowerCase()} after {row.steps_stored} of {row.steps} minutes. {row.error}</p>}
      {graphed.error && !graph && <p className="wb-warn">The equipment could not be read. {graphed.error}</p>}
      {!known && <p className="wb-warn" data-testid="op-unknown">The model of this forecast has no “{address.object}”. This is its first equipment instead.</p>}
      {address.minute !== null && series && found < 0 && rows.length > 0 && <p className="wb-warn">Minute {address.minute} has no forecast. This is the newest one instead.</p>}
      <div className="op-grid">
        <section className="wb-box op-alerts" aria-label="Alerts"><h3>Alerts</h3>
          <Alerts server={server} row={row} graph={graph} round={again} all={list} reference={address.reference} alert={address.alert} onReference={(reference) => go({ reference, alert: '' })} onAlert={onAlert} onShow={showMinute} /></section>
        <div className="op-main">
        <section ref={air} className="wb-box op-air" aria-label="Air system"><h3>Air system</h3>
          <nav className="op-trail" aria-label="Way so far" data-testid="op-trail">
            <button type="button" disabled={!before} data-testid="op-back-one" onClick={() => visit(before)}>← Back</button>
            <ol className="fc-scroll" ref={(e) => { if (e) e.scrollLeft = e.scrollWidth; }}>{trail.map((id) => <li key={id}><button type="button" className="wb-link" aria-current={id === object ? 'location' : undefined} onClick={() => visit(id)}>{nameOf(graph, id)}</button></li>)}</ol>
          </nav>
          {graph && loop ? <Schematic graph={graph} loop={loop} step={step} chosen={shown} onChoose={visit} /> : <p className="wb-muted">{graph ? 'The model has no air system that could be drawn.' : 'Reading the equipment…'}</p>}
          <small>Made from the relations in the model of this forecast. {step && step.status !== 'issued' ? `The forecast for ${clock(step.target, tz)} was withheld, so it has no values.` : `Values are predictions for ${step ? clock(step.target, tz) : 'the chosen minute'}.`}{graph && object && object !== loop && !shown ? ` ${nameOf(graph, object)} is not in the picture.` : ''}</small></section>
        <section className="wb-box op-minutes" aria-label="Minute by minute"><div className="wb-head"><h3>{point ? `${nameOf(graph, object)} minute by minute` : 'Minute by minute'}</h3>
          {points.length > 1 && <label className="wb-pick">Point<select value={point} data-testid="op-point" onChange={(e) => go({ point: e.target.value })}>{points.map((b) => <option key={b.point} value={b.point}>{b.point}{b.object === object ? '' : `, ${nameOf(graph, b.object!)}`}</option>)}</select></label>}</div>
          {minutes.error && !series ? <p className="wb-warn">{minutes.error}</p> : !series ? <p className="wb-muted" role="status">Reading the minutes…</p> : !rows.length ? <p className="wb-muted">No minute has a prediction yet.</p> : (
            <>
              {!point && <p className="wb-warn">No sensor of {nameOf(graph, object)} is part of this forecast. The lines are those of {spare}, to choose a minute.</p>}
              <MinuteChart series={series} index={index} expired={expired} tz={tz} onIndex={toMinute} />
              {step && shownMinute && <Evidence step={step} series={series} row={shownMinute} />}
              <MinuteTable series={series} index={index} expired={expired} tz={tz} onIndex={toMinute} />
            </>
          )}</section>
        <div className="op-pair">
        <section className="wb-box op-object" aria-label="Chosen object" aria-busy={waiting}>
          <h3 data-testid="op-object" tabIndex={-1} ref={title}>{nameOf(graph, object)}</h3>
          {place && graph ? <PlaceCard place={place} graph={graph} tz={tz} onGo={stepTo} /> : <p className={placed.error ? 'wb-warn' : 'wb-muted'}>{placed.error ? `Its values could not be read. ${placed.error}` : series && !rows.length ? 'No minute has a prediction yet.' : 'Reading its values…'}</p>}
        </section>
        <section className="wb-box op-shape" aria-label="Building"><h3>Building</h3>
          <ModelGeometry key={round} server={server} version={row.model.version_id ?? row.model.sha256.slice(0, 12)} sha256={row.model.sha256} selected={graph && zone ? nameOf(graph, zone) : null} onSelect={(name) => { const z = graph?.zones.find((x) => x.name === name); if (z) visit(z.id); }} /></section>
        </div>
        </div>
      </div>
    </Tz.Provider>
  );
}
