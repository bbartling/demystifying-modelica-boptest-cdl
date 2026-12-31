import { useEffect, useMemo, useRef, useState } from 'react';
import { clock, lines, offsetAt, type Series, ticks } from '../../lib/forecast';
import { during, pageOf, type Span, unusableOf, withheldOf } from '../../lib/operator';
import { axis } from '../../lib/units';
import { useUnits } from '../../lib/useUnits';

/** Each line has its own dash and its own mark, so that it can be told apart without colour. */
const LINES = [
  { key: 'measured', color: 'var(--real)', width: 2.5, dash: undefined, mark: 'dot' },
  { key: 'predicted', color: 'var(--sim)', width: 2, dash: undefined, mark: 'ring' },
  { key: 'simulated', color: 'var(--text)', width: 1.75, dash: '9 5', mark: 'square' },
  { key: 'last_known', color: 'var(--muted)', width: 2, dash: '2 4', mark: 'cross' },
] as const;
type Key = (typeof LINES)[number]['key'];
const NAMES: Record<Key, string> = { measured: 'Observed', predicted: 'Forecast made one minute before', simulated: 'Physics alone', last_known: 'Last reading, nothing changes' };
const PAGES = [[0, 'All'], [360, '6 h'], [60, '1 h']] as const;

function Mark({ kind, x, y, color }: { kind: (typeof LINES)[number]['mark']; x: number; y: number; color: string }) {
  if (kind === 'dot') return <circle cx={x} cy={y} r="3.5" fill={color} />;
  if (kind === 'ring') return <circle cx={x} cy={y} r="3.5" fill="var(--panel)" stroke={color} strokeWidth="2" />;
  if (kind === 'square') return <rect x={x - 3} y={y - 3} width="6" height="6" fill="var(--panel)" stroke={color} strokeWidth="1.75" />;
  return <path d={`M${x - 3.5} ${y - 3.5}l7 7m0-7l-7 7`} stroke={color} strokeWidth="1.75" />;
}

export function MinuteChart({ series, index, expired, tz, onIndex }: { series: Series; index: number; expired: Span[]; tz: string | null; onIndex: (i: number) => void }) {
  const box = useRef<HTMLDivElement>(null), { mode, num } = useUnits();
  const [width, setWidth] = useState(700);
  const [size, setSize] = useState(0);
  const [hidden, setHidden] = useState<Key[]>([]);
  useEffect(() => {
    if (!box.current) return;
    const watch = new ResizeObserver(([e]) => setWidth(Math.max(260, Math.round(e.contentRect.width))));
    watch.observe(box.current);
    return () => watch.disconnect();
  }, []);
  const [from, to] = pageOf(series.rows.length, index, size);
  const rows = useMemo(() => series.rows.slice(from, to), [series, from, to]);
  const shown = LINES.filter((l) => !hidden.includes(l.key));
  const lanes = useMemo(() => [{ name: 'Forecast withheld', spans: withheldOf(series.rows) }, { name: 'Command expired', spans: expired }, { name: 'No usable reading', spans: unusableOf(series.rows) }], [series, expired]);
  const L = 46, R = width - 12, top = 10, bottom = 230, lane = 25, end = bottom + 24 + lanes.length * lane;
  const first = Date.parse(rows[0].target), last = Date.parse(rows[rows.length - 1].target);
  const x = (t: number) => L + ((R - L) * (t - first)) / Math.max(60_000, last - first);
  const drawn = useMemo(() => {
    const keys = LINES.filter((l) => !hidden.includes(l.key)).map((l) => l.key);
    let a = Infinity, b = -Infinity;
    for (const r of rows) for (const k of keys) if (r[k] != null) { a = Math.min(a, r[k]!); b = Math.max(b, r[k]!); }
    if (a > b) [a, b] = [0, 1];
    const pad = Math.max((b - a) * 0.08, 0.05), y = (v: number) => bottom - ((bottom - top) * (v - a + pad)) / (b - a + 2 * pad);
    const px = (t: number) => L + ((R - L) * (t - first)) / Math.max(60_000, last - first);
    return { y, yt: axis(ticks, a - pad, b + pad, series.unit, mode), path: Object.fromEntries(keys.map((k) => [k, lines(rows.map((r) => ({ target: r.target, v: r[k] })), px, y)])) as Record<Key, string> };
  }, [rows, hidden, R, first, last, series.unit, mode]);
  const every = [300e3, 900e3, 3600e3, 3 * 3600e3, 6 * 3600e3].find((s) => (last - first) / s <= width / 80) ?? 12 * 3600e3, shift = offsetAt(first, tz ?? 'UTC');
  const hours: number[] = [];
  for (let t = Math.ceil((first + shift) / every) * every - shift; t <= last; t += every) hours.push(t);
  const row = series.rows[index], at = x(Date.parse(row.target));
  const pick = (e: React.PointerEvent<SVGSVGElement>) => {
    const r = e.currentTarget.getBoundingClientRect();
    const t = first + (((e.clientX - r.left) * (width / r.width) - L) / (R - L)) * (last - first);
    onIndex(from + Math.min(rows.length - 1, Math.max(0, Math.round((t - first) / 60_000))));
  };
  const marks = lanes.flatMap((l) => during(l.spans, row.k).map((s) => `${l.name}${s.text === 'withheld' ? '' : `: ${s.text}`}`));
  return (
    <figure className="op-chart" data-testid="op-chart">
      <div className="op-chart-head">
        <figcaption className="op-lines">
          {LINES.map((l) => (
            <button key={l.key} type="button" aria-pressed={!hidden.includes(l.key)} title="Show or hide this line" onClick={() => setHidden((h) => (h.includes(l.key) ? h.filter((k) => k !== l.key) : h.length < 3 ? [...h, l.key] : h))}>
              <svg width="34" height="12" aria-hidden="true"><line x1="0" x2="34" y1="6" y2="6" stroke={l.color} strokeWidth={l.width} strokeDasharray={l.dash} /><Mark kind={l.mark} x={17} y={6} color={l.color} /></svg>
              <span>{l.key === 'measured' && series.origin === 'synthetic' ? 'Observed, made sensor' : NAMES[l.key]}</span><b data-testid={`op-at-${l.key}`}>{l.key === 'predicted' && row.status !== 'issued' ? row.status : num(row[l.key], series.unit)}</b>
            </button>
          ))}
        </figcaption>
        <div className="seg" role="group" aria-label="Length of the picture">{PAGES.map(([n, text]) => <button key={n} type="button" aria-pressed={size === n} onClick={() => setSize(n)}>{text}</button>)}</div>
      </div>
      <div ref={box}>
        <svg className="fc-plot" viewBox={`0 0 ${width} ${end + 4}`} role="img" aria-label={`${series.point} from ${clock(rows[0].target, tz)} to ${clock(rows[rows.length - 1].target, tz)}. The table below has the same values.`} onPointerDown={pick} onPointerMove={(e) => { if (e.buttons) pick(e); }}>
          {drawn.yt.map((v) => <g key={v.text}><line x1={L} x2={R} y1={drawn.y(v.at)} y2={drawn.y(v.at)} stroke="var(--line)" /><text x={L - 6} y={drawn.y(v.at) + 4} textAnchor="end">{v.text}</text></g>)}
          {hours.map((t) => <text key={t} x={Math.min(R - 14, Math.max(L + 14, x(t)))} y={bottom + 16} textAnchor="middle">{new Date(t + offsetAt(t, tz ?? 'UTC')).toISOString().slice(11, 16)}</text>)}
          {[...shown].reverse().map((l) => <path key={l.key} d={drawn.path[l.key]} fill="none" stroke={l.color} strokeWidth={l.width} strokeDasharray={l.dash} strokeLinecap={l.dash ? 'butt' : 'round'} />)}
          {lanes.map((l, i) => {
            const y = bottom + 24 + i * lane, inside = l.spans.map((s) => ({ ...s, from: Math.max(s.from, rows[0].k), to: Math.min(s.to, rows[rows.length - 1].k) })).filter((s) => s.from <= s.to);
            const minutes = new Set(inside.flatMap((s) => Array.from({ length: s.to - s.from + 1 }, (_, n) => s.from + n))).size;
            return (
              <g key={l.name}>
                <text x={L} y={y + 11}>{l.name}: {minutes ? `${minutes} min` : 'none'}</text>
                <line x1={L} x2={R} y1={y + 18.5} y2={y + 18.5} stroke="var(--line)" />
                {inside.map((s) => { const a = x(first + (s.from - rows[0].k) * 60_000), b = x(first + (s.to - rows[0].k) * 60_000); return <rect key={`${s.from}${s.text}`} x={a - 1} y={y + 15} width={Math.max(3, b - a + 2)} height="7" fill="var(--warn)"><title>{s.text}</title></rect>; })}
              </g>
            );
          })}
          <line x1={at} x2={at} y1={top} y2={end} stroke="var(--text)" strokeWidth="1" />
          {shown.map((l) => (row[l.key] == null ? null : <Mark key={l.key} kind={l.mark} x={at} y={drawn.y(row[l.key]!)} color={l.color} />))}
        </svg>
      </div>
      <input type="range" min={0} max={series.rows.length - 1} value={index} aria-label="Minute" aria-valuetext={`${clock(row.target, tz)}, observed ${num(row.measured, series.unit)}, forecast ${row.status === 'issued' ? num(row.predicted, series.unit) : row.status}${marks.length ? `, ${marks.join(', ')}` : ''}`} data-testid="op-minute" onChange={(e) => onIndex(Number(e.target.value))} />
      <p className="op-now" data-testid="op-now"><b>{clock(row.target, tz)}</b>{marks.map((m) => <span key={m} className="op-flag">{m}</span>)}</p>
    </figure>
  );
}

const PER_PAGE = 30;

/** The values of the picture as text, half an hour at a time around the chosen minute. */
export function MinuteTable({ series, index, expired, tz, onIndex }: { series: Series; index: number; expired: Span[]; tz: string | null; onIndex: (i: number) => void }) {
  const [from, to] = pageOf(series.rows.length, index, PER_PAGE), { num } = useUnits();
  return (
    <details data-testid="op-table">
      <summary>The same values as a table</summary>
      <div className="op-pager">
        <button type="button" disabled={from === 0} onClick={() => onIndex(from - 1)}>Earlier</button>
        <span>{clock(series.rows[from].target, tz)} to {clock(series.rows[to - 1].target, tz)}</span>
        <button type="button" disabled={to === series.rows.length} onClick={() => onIndex(to)}>Later</button>
      </div>
      <div className="fc-scroll" tabIndex={0} role="group" aria-label="Values by minute"><table>
        <thead><tr><th>Minute</th><th>Observed</th><th>Forecast</th><th>Physics alone</th><th>Last reading</th><th className="fc-left">Marks</th></tr></thead>
        <tbody>{series.rows.slice(from, to).map((r, i) => (
          <tr key={r.k} className={from + i === index ? 'on' : ''}>
            <td><button type="button" className="wb-link" aria-current={from + i === index} onClick={() => onIndex(from + i)}>{clock(r.target, tz)}</button></td>
            <td>{num(r.measured, series.unit)}</td><td>{r.status === 'issued' ? num(r.predicted, series.unit) : r.status}</td><td>{num(r.simulated, series.unit)}</td><td>{num(r.last_known, series.unit)}</td>
            <td className="fc-left">{[r.status === 'issued' ? '' : r.status, ...during(expired, r.k).map((s) => `expired: ${s.text}`), r.gap ?? ''].filter(Boolean).join('; ')}</td>
          </tr>
        ))}</tbody>
      </table></div>
    </details>
  );
}
