import { type KeyboardEvent, lazy, type PointerEvent, Suspense, useEffect, useMemo, useRef, useState } from 'react';
import { arrange, type Box, fold, type FlowDoc, type Network, type Places, readingOf, step, type Way, type Wire } from '../../lib/flow';
import type { TwinServer } from '../../lib/twinServer';
import { formatTemp } from '../../lib/units';
import { useUnits } from '../../lib/useUnits';
import { Problem, useDoc, useJob } from '../workbench/parts';
import './hvac.css';

const ModelGeometry = lazy(() => import('../geometry/ModelGeometry').then((m) => ({ default: m.ModelGeometry })));
const W = 156, H = 46, COLUMN = 226, ROW = 74, PAD = 24, BACK = 34;
const WAYS: [Way, string][] = [['all', 'Whole circle'], ['supply', 'Supply'], ['return', 'Return']];
const x = (c: number) => PAD + c * COLUMN, y = (r: number) => PAD + r * ROW;
const cut = (text: string, n: number) => (text.length > n ? `…${text.slice(text.length - n + 1)}` : text);
type Sample = Record<string, number | null>;

/** Every network of a model, drawn from its own nodes and connectors. `sample` is one minute of a run of the same model, or null. */
export function FlowDiagrams({ server, sample = null, from = '', version = 'active', onIdf }: { server: TwinServer; sample?: Sample | null; from?: string; version?: string; onIdf?: () => void }) {
  const { doc, error, status, reload } = useDoc<FlowDoc>(server, `/api/model/flow?version=${encodeURIComponent(version)}`);
  const [chosen, setChosen] = useState('');
  if (status === 404) return <p className="wb-muted">This server is older and draws no systems.</p>;
  if (error) return <Problem failure={new Error(error)} onRetry={reload} />;
  if (!doc) return <p role="status">Reading the systems of the model…</p>;
  const net = doc.networks.find((n) => n.id === chosen) ?? doc.networks[0];
  return (
    <section className="models-card flow" data-testid="flow">
      <h2>Air and water of model {doc.version_id}</h2>
      {doc.networks.length > 0 && (
        <div className="flow-nets" role="group" aria-label="System">
          {doc.networks.map((n) => <button key={n.id} type="button" aria-pressed={n === net} data-testid="flow-network" onClick={() => setChosen(n.id)}><b>{n.name}</b><small>{n.medium}{n.missing.length ? ` · ⚠ ${n.missing.length} open` : ''}</small></button>)}
        </div>
      )}
      {net ? <One key={`${doc.sha256} ${net.id}`} server={server} version={version} net={net} networks={doc.networks} places={doc.places[net.id] ?? {}} sample={sample} from={from} onNetwork={setChosen} onIdf={onIdf} />
        : <p>This model has no air loop and no water loop.</p>}
      {doc.alone.length > 0 && <details open={!doc.networks.length}><summary>{doc.alone.length} parts outside these systems</summary><ul className="wb-plain">{doc.alone.map((a) => <li key={a.id}><b>{a.name}</b> ({a.category}): {a.why}</li>)}</ul></details>}
    </section>
  );
}

function path(a: [number, number], b: [number, number], closes: boolean, floor: number): string {
  const [ax, ay] = [x(a[0]) + W, y(a[1]) + H / 2], [bx, by] = [x(b[0]), y(b[1]) + H / 2];
  if (closes || bx < ax) return `M${ax} ${ay} h16 V${floor} H${bx - 16} V${by} H${bx - 2}`; // the way back runs below everything
  const middle = (ax + bx) / 2;
  return ay === by ? `M${ax} ${ay} H${bx - 2}` : `M${ax} ${ay} H${middle} V${by} H${bx - 2}`;
}

function One({ server, version, net, networks, places, sample, from, onNetwork, onIdf }: { server: TwinServer; version: string; net: Network; networks: Network[]; places: Places; sample: Sample | null; from: string; onNetwork: (id: string) => void; onIdf?: () => void }) {
  const { mode } = useUnits();
  const [opened, setOpened] = useState<ReadonlySet<string>>(new Set());
  const [way, setWay] = useState<Way>('all');
  const [picked, setPicked] = useState<string | null>(null);
  const [moving, setMoving] = useState(false);
  const [moved, setMoved] = useState<Places>(places);
  const [stored, setStored] = useState<Places>(places);
  const [in3d, setIn3d] = useState<string | null>(null);
  const { busy, failure, run } = useJob();
  const svg = useRef<SVGSVGElement>(null);
  const drag = useRef<{ id: string; dx: number; dy: number } | null>(null);
  const { boxes, wires } = useMemo(() => fold(net, opened, way), [net, opened, way]);
  const at = useMemo(() => arrange(boxes, wires, moved), [boxes, wires, moved]);
  const box = boxes.find((b) => b.id === picked) ?? null;
  const columns = Math.max(0, ...[...at.values()].map(([c]) => c)), rows = Math.max(0, ...[...at.values()].map(([, r]) => r));
  const width = x(columns) + W + PAD + 16, floor = y(rows) + H + BACK / 2, height = floor + BACK / 2;
  const temp = (v: number) => formatTemp(v, mode);
  useEffect(() => { if (picked) (svg.current?.querySelector(`[data-box="${CSS.escape(picked)}"]`) as SVGGElement | null)?.focus({ preventScroll: false }); }, [picked]);

  const toggle = (id: string) => { setOpened((o) => { const next = new Set(o); if (!next.delete(id)) next.add(id); return next; }); setPicked(null); };
  const shift = (id: string, dc: number, dr: number) => { const p = at.get(id)!; setMoved((m) => ({ ...m, [id]: [Math.max(0, p[0] + dc), Math.max(0, p[1] + dr)] })); };
  const keys = (e: KeyboardEvent, b: Box) => {
    if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); if (b.group && picked === b.id) toggle(b.id); else setPicked(b.id); return; }
    if (!e.key.startsWith('Arrow')) return;
    e.preventDefault();
    if (moving && e.shiftKey) { shift(b.id, e.key === 'ArrowRight' ? 0.5 : e.key === 'ArrowLeft' ? -0.5 : 0, e.key === 'ArrowDown' ? 0.5 : e.key === 'ArrowUp' ? -0.5 : 0); return; }
    const next = step(b.id, e.key, wires, at);
    if (next) setPicked(next);
  };
  const point = (e: PointerEvent) => { const r = svg.current!.getBoundingClientRect(); return [(e.clientX - r.left - PAD) / COLUMN, (e.clientY - r.top - PAD) / ROW]; };
  const text = (w: Wire) => {
    const r = readingOf(w, sample);
    return r.temp ? (r.temp.high - r.temp.low < 0.05 ? temp(r.temp.low) : `${temp(r.temp.low)} to ${temp(r.temp.high)}`) : '';
  };
  const name = (id: string | null) => net.parts.find((p) => p.id === id)?.name ?? id ?? net.name;
  const around = box ? { into: wires.filter((w) => w.to === box.id), out: wires.filter((w) => w.from === box.id) } : null;
  const label = (id: string) => boxes.find((b) => b.id === id)?.label ?? id;
  const same = JSON.stringify(moved) === JSON.stringify(stored);
  const save = (next: Places) => run('save', async () => { await server.request(`/api/model/flow/layout?version=${encodeURIComponent(version)}`, { method: 'PUT', body: { network: net.id, places: next } }); setMoved(next); setStored(next); });
  return (
    <>
      <div className="flow-bar">
        <div className="seg" role="group" aria-label="Direction">{WAYS.map(([w, t]) => <button key={w} type="button" aria-pressed={way === w} onClick={() => { setWay(w); setPicked(null); }}>{t}</button>)}</div>
        {opened.size > 0 && <button type="button" onClick={() => setOpened(new Set())}>Fold repeats again</button>}
        <button type="button" aria-pressed={moving} onClick={() => setMoving(!moving)}>Move boxes</button>
        {moving && <><button type="button" disabled={same || !!busy} onClick={() => void save(moved)}>Save places</button><button type="button" disabled={!Object.keys(moved).length || !!busy} onClick={() => void save({})}>Automatic places</button></>}
        <span className="wb-muted">{sample ? `Temperatures of ${from}.` : 'No values: no run of this model is shown.'} {moving ? 'Drag a box, or Shift with an arrow key. Connections stay.' : 'Arrow keys follow the flow.'}</span>
      </div>
      <Problem failure={failure} />
      <div className="flow-stage" tabIndex={-1}>
        <svg ref={svg} width={width} height={height} viewBox={`0 0 ${width} ${height}`} role="group" aria-label={`${net.name}: ${boxes.length} boxes and ${wires.length} connections. The same is in the table below.`}
          onPointerMove={(e) => { if (drag.current) { const [c, r] = point(e); setMoved((m) => ({ ...m, [drag.current!.id]: [Math.max(0, Math.round((c - drag.current!.dx) * 4) / 4), Math.max(0, Math.round((r - drag.current!.dy) * 4) / 4)] })); } }}
          onPointerUp={() => { drag.current = null; }} onPointerLeave={() => { drag.current = null; }}>
          <defs>{['there', 'back'].map((k) => <marker key={k} id={`flow-${k}`} viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" orient="auto"><path d="M0 0 L8 4 L0 8 z" className={`flow-head ${k}`} /></marker>)}</defs>
          {wires.map((w) => {
            const a = at.get(w.from)!, b = at.get(w.to)!, back = w.section === 'return';
            const t = text(w), low = w.closes || x(b[0]) < x(a[0]) + W;
            return (
              <g key={`${w.from} ${w.to} ${w.section}`} className={`flow-wire ${back ? 'back' : 'there'}${picked === w.from || picked === w.to ? ' near' : ''}`}>
                <path d={path(a, b, w.closes, floor)} markerEnd={`url(#flow-${back ? 'back' : 'there'})`}><title>{`${label(w.from)} → ${label(w.to)}, ${w.links.length === 1 ? `node ${w.links[0].node}` : `${w.links.length} nodes`}`}</title></path>
                {t && <text x={low ? (x(a[0]) + x(b[0]) + W) / 2 : x(b[0]) - 8} y={low ? floor - 5 : y(b[1]) + H / 2 - 5} textAnchor={low ? 'middle' : 'end'}>{t}</text>}
              </g>
            );
          })}
          {boxes.map((b) => {
            const [c, r] = at.get(b.id)!;
            return (
              <g key={b.id} data-box={b.id} role="button" tabIndex={0} aria-pressed={picked === b.id} aria-label={`${b.label}, ${b.sub}${b.open ? `, ${b.open} open ${b.open === 1 ? 'end' : 'ends'}` : ''}`} className={`flow-box${b.group ? ' many' : ''}${b.bypass ? ' bypass' : ''}${b.open ? ' open' : ''}${picked === b.id ? ' picked' : ''}`} transform={`translate(${x(c)} ${y(r)})`}
                onClick={() => setPicked(b.id)} onDoubleClick={() => b.group && toggle(b.id)} onKeyDown={(e) => keys(e, b)}
                onPointerDown={(e) => { if (moving) { const [pc, pr] = point(e); drag.current = { id: b.id, dx: pc - c, dy: pr - r }; } }}>
                {b.group && <rect x="5" y="5" width={W} height={H} rx="6" />}
                <rect width={W} height={H} rx="6" />
                <text x="9" y="19" className="flow-name">{cut(b.label, 21)}<title>{b.label}</title></text>
                <text x="9" y="36" className="flow-sub">{b.open ? `⚠ ${b.open} open ${b.open === 1 ? 'end' : 'ends'}` : b.sub}{b.part && b.part.also_in.length > 0 ? ' · shared' : ''}</text>
              </g>
            );
          })}
        </svg>
      </div>
      <p className="flow-key"><span className="there">to the rooms or coils</span><span className="back">back</span><span className="bypass">bypass</span><span className="open">open end</span></p>

      {box && around && (
        <div className="flow-detail" role="status" data-testid="flow-detail">
          <h3>{box.label}</h3>
          {box.part && <p>{box.part.object ?? 'Not in the model'}{box.part.line ? `, line ${box.part.line} of the IDF` : ''}{box.part.bypass ? '. A bypass: only pipes, beside the other branches' : ''}. {onIdf && box.part.line && <button type="button" className="wb-link" onClick={onIdf}>Open the IDF</button>}</p>}
          {box.group && <p>{box.group.members.length} equal branches: {box.group.objects.join(', ')}. <button type="button" data-testid="flow-unfold" onClick={() => toggle(box.id)}>Show each</button></p>}
          {box.part?.also_in.map((n) => <p key={n}>Also in <button type="button" className="wb-link" onClick={() => onNetwork(n)}>{networks.find((q) => q.id === n)?.name ?? n}</button></p>)}
          <p>From: {around.into.map((w) => label(w.from)).join(', ') || 'nothing in this drawing'}. To: {around.out.map((w) => label(w.to)).join(', ') || 'nothing in this drawing'}.</p>
          {[...new Set(box.part?.zones ?? [])].map((z) => <button key={z} type="button" onClick={() => setIn3d(net.parts.find((p) => p.id === z)?.name ?? null)} disabled={!net.parts.some((p) => p.id === z)}>Show its zone in 3D</button>)}
        </div>
      )}
      {in3d && <div className="flow-3d"><button type="button" onClick={() => setIn3d(null)}>Close 3D</button><Suspense fallback={<p>Loading the drawing…</p>}><ModelGeometry server={server} version={version} selected={in3d} onSelect={setIn3d} /></Suspense></div>}
      {net.missing.length > 0 && <div className="wb-warn" data-testid="flow-missing"><p>⚠ {net.missing.length} open {net.missing.length === 1 ? 'end' : 'ends'}. Nothing was joined to close them.</p><ul>{net.missing.slice(0, 50).map((g, i) => <li key={i}><b>{name(g.part)}</b>, node {g.node}: {g.why}</li>)}</ul>{net.missing.length > 50 && <p>{net.missing.length - 50} more.</p>}</div>}
      <details>
        <summary>All {net.links.length} connections as a table</summary>
        <div className="wb-scroll"><table><thead><tr><th>From</th><th>To</th><th>Way</th><th>Node</th><th>Proof</th><th>Temperature</th><th>Flow</th></tr></thead>
          <tbody>{net.links.map((l) => { const t = l.points.temp_c && sample ? sample[l.points.temp_c] : null, f = l.points.flow_kg_s && sample ? sample[l.points.flow_kg_s] : null; return <tr key={`${l.from} ${l.to} ${l.node} ${l.section}`}><th>{name(l.from)}</th><td>{name(l.to)}</td><td>{l.section}</td><td><code>{l.node}</code></td><td>{l.by === 'node' ? 'same node' : l.by === 'connector' ? 'connector' : 'loop object'}</td><td>{t != null ? temp(t) : l.points.temp_c ? 'no value' : 'no point'}</td><td>{f != null ? `${f.toFixed(3)} kg/s` : l.points.flow_kg_s ? 'no value' : 'no point'}</td></tr>; })}</tbody></table></div>
      </details>
    </>
  );
}
