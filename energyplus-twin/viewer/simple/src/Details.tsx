import { memo, useDeferredValue, useEffect, useMemo, useRef, useState } from 'react';

interface Setting { id: string; name: string; effective: unknown; explanation: string; type: string; units: string | null; choice_help?: Record<string, string>; default: unknown }
interface Weather { place: string; source: string; latitude: number; longitude: number; elevation_m: number; days: { month: number; day: number; low: number; high: number; sun: number }[] }
const MONTHS = 'Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec'.split(' ');
const F = (c: number) => Math.round(c * 1.8 + 32);
const spaced = (v: unknown) => String(v).replace(/([a-z])([A-Z])/g, '$1 $2');

/** The lowest and highest temperature of every day of the weather file, and the sun below. */
function Year({ w }: { w: Weather }) {
  const [on, setOn] = useState<number | null>(null), n = w.days.length, W = 1100, H = 230;
  const top = Math.max(...w.days.map((d) => F(d.high))) + 4, low = Math.min(...w.days.map((d) => F(d.low))) - 4, sun = Math.max(...w.days.map((d) => d.sun), 1);
  const y = (f: number) => 6 + ((top - f) / (top - low)) * (H - 66), x = (i: number) => (i / n) * W, d = on === null ? null : w.days[on];
  const lines = [0, 32, 70, 100].filter((f) => f > low && f < top), peak = w.days.reduce((a, b) => (b.high > a.high ? b : a)), cold = w.days.reduce((a, b) => (b.low < a.low ? b : a));
  const date = (q: { month: number; day: number }) => `${MONTHS[q.month - 1]} ${q.day}`;
  return (
    <div className="weather">
      <div className="facts"><p><b>{w.place}</b>{w.source}</p><p><b>{F(cold.low)}°F</b>Coldest, {date(cold)}</p><p><b>{F(peak.high)}°F</b>Hottest, {date(peak)}</p></div>
      <div className="year" onPointerLeave={() => setOn(null)} onPointerMove={(e) => { const r = e.currentTarget.getBoundingClientRect(); setOn(Math.max(0, Math.min(n - 1, Math.floor(((e.clientX - r.left) / r.width) * n)))); }}>
        <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" role="img" aria-label={`Daily temperatures of ${w.place}, from ${F(cold.low)} to ${F(peak.high)} °F`}>
          {lines.map((f) => <path key={f} className="grid" d={`M0 ${y(f)}H${W}`} vectorEffect="non-scaling-stroke" />)}
          {w.days.map((q, i) => <rect key={i} className="temp" data-on={on === i || undefined} x={x(i)} width={(W / n) * 0.8} y={y(F(q.high))} height={Math.max(1, y(F(q.low)) - y(F(q.high)))} />)}
          {w.days.map((q, i) => <rect key={i} className="sunny" x={x(i)} width={(W / n) * 0.8} y={H - (q.sun / sun) * 44} height={(q.sun / sun) * 44} />)}
        </svg>
        {lines.map((f) => <span key={f} className="mark" style={{ top: `${(y(f) / H) * 100}%` }}>{f}°</span>)}
        {d && <div className="says" style={{ left: `${Math.min(88, Math.max(8, (on! / n) * 100))}%` }}>{date(d)} <b>{F(d.low)}° to {F(d.high)}°F</b> sun {d.sun.toFixed(1)} kWh/m²</div>}
      </div>
      <div className="names">{MONTHS.map((m) => <span key={m}>{m}</span>)}</div>
      <p className="key"><i className="temp" />Low to high each day<i className="sunny" />Sun</p>
    </div>
  );
}

const KEY = ['conduction', 'inside_convection', 'outside_convection', 'zone_air', 'timestep', 'solar', 'shadow_method', 'radiant_exchange', 'sky_temp', 'terrain', 'max_warmup', 'temp_tol', 'load_tol', 'max_hvac_iter'];
function Settings({ all }: { all: Setting[] }) {
  return (
    <dl className="settings">
      {KEY.map((k) => all.find((s) => s.id === k)).filter((s): s is Setting => Boolean(s) && s!.effective !== null).map((s) => (
        <div key={s.id}><dt>{s.name}</dt><dd>{spaced(s.effective)}{s.units ? ` ${s.units}` : ''}</dd><p>{s.choice_help?.[String(s.effective)] ?? s.explanation}</p></div>
      ))}
    </dl>
  );
}

const CHUNK = 400, ROW = 20;
/** 400 lines. The browser skips drawing what is far away and still finds it with Ctrl+F. */
const Lines = memo(function Lines({ text, from, count }: { text: string; from: number; count: number }) {
  const numbers = useMemo(() => Array.from({ length: count }, (_, i) => from + i + 1).join('\n'), [from, count]);
  return <div className="lines" style={{ containIntrinsicSize: `auto ${count * ROW}px` }}><i data-numbers={numbers} aria-hidden="true" /><pre>{text}</pre></div>;
});

function Idf({ text }: { text: string }) {
  const rows = useMemo(() => text.replace(/\r/g, '').split('\n'), [text]), [word, setWord] = useState(''), [at, setAt] = useState(0), box = useRef<HTMLDivElement>(null);
  const look = useDeferredValue(word.trim().toLowerCase());
  const hits = useMemo(() => (look.length > 1 ? rows.flatMap((r, i) => (r.toLowerCase().includes(look) ? [i] : [])) : []), [rows, look]);
  const kinds = useMemo(() => { // the first line of every object class
    const seen = new Map<string, number>();
    let open = false;
    rows.forEach((r, i) => { const code = r.split('!')[0].trim(); if (!code) return; if (!open) { const k = code.split(/[,;]/)[0].trim(); if (!seen.has(k)) seen.set(k, i); } open = !code.endsWith(';'); });
    return [...seen].sort((a, b) => a[0].localeCompare(b[0]));
  }, [rows]);
  const [line, setLine] = useState<number | null>(null);
  const go = (i: number) => { setLine(i); box.current!.scrollTop = Math.max(0, i * ROW - box.current!.clientHeight / 2 + ROW); };
  useEffect(() => { setAt(0); if (hits.length) go(hits[0]); else setLine(null); }, [hits]);
  const step = (by: number) => { if (!hits.length) return; const n = (at + by + hits.length) % hits.length; setAt(n); go(hits[n]); };
  const chunks = useMemo(() => Array.from({ length: Math.ceil(rows.length / CHUNK) }, (_, i) => rows.slice(i * CHUNK, (i + 1) * CHUNK)), [rows]);
  return (
    <div className="idf">
      <form onSubmit={(e) => { e.preventDefault(); step(1); }}>
        <input type="search" placeholder="Search the IDF" aria-label="Search the IDF" value={word} onChange={(e) => setWord(e.target.value)} onKeyDown={(e) => { if (e.key === 'Enter' && e.shiftKey) { e.preventDefault(); step(-1); } }} />
        {look.length > 1 && <span role="status">{hits.length ? `${at + 1} of ${hits.length.toLocaleString('en-US')}` : 'Nothing found'}</span>}
        <button type="button" disabled={!hits.length} onClick={() => step(-1)} aria-label="Previous">↑</button><button disabled={!hits.length} aria-label="Next">↓</button>
        <select aria-label="Jump to a kind of object" value="" onChange={(e) => go(Number(e.target.value))}><option value="" disabled>Jump to…</option>{kinds.map(([k, i]) => <option key={k} value={i}>{k}</option>)}</select>
      </form>
      <div className="text" ref={box} tabIndex={0}>
        <div>{line !== null && <em style={{ top: line * ROW }} />}{chunks.map((c, i) => <Lines key={i} from={i * CHUNK} count={c.length} text={c.join('\n')} />)}</div>
      </div>
      <p className="note">{rows.length.toLocaleString('en-US')} lines. Ctrl+F works too.</p>
    </div>
  );
}

const TABS = ['Weather', 'Heat balance', 'IDF file'] as const;
/** What the model is run with: for whoever wants to look closer. */
export default function Details({ id }: { id: string }) {
  const [tab, setTab] = useState<(typeof TABS)[number]>('Weather'), [error, setError] = useState('');
  const [weather, setWeather] = useState<Weather | null>(null), [all, setAll] = useState<Setting[] | null>(null), [text, setText] = useState<string | null>(null);
  useEffect(() => {
    let alive = true;
    const [path, put] = tab === 'Weather' ? ['weather', async (r: Response) => { const b = await r.json(); if (alive) setWeather(b); }] as const
      : tab === 'Heat balance' ? ['physics', async (r: Response) => { const b = await r.json(); if (alive) setAll(b.sections.flatMap((s: { settings: Setting[] }) => s.settings)); }] as const
      : ['idf', async (r: Response) => { const b = await r.text(); if (alive) setText(b); }] as const;
    setError('');
    fetch(`data/${id}/${path}`).then(async (r) => { if (!r.ok) throw new Error((await r.json()).error); await put(r); }).catch((e) => alive && setError(String(e.message)));
    return () => { alive = false; };
  }, [id, tab]);
  const wait = <div className="wait"><i /></div>;
  return (
    <div className="details">
      <div className="switch" role="group" aria-label="Model details">{TABS.map((t) => <button key={t} aria-pressed={tab === t} onClick={() => setTab(t)}>{t}</button>)}</div>
      {error ? <p className="error">{error}</p> : tab === 'Weather' ? (weather ? <Year w={weather} /> : wait) : tab === 'Heat balance' ? (all ? <Settings all={all} /> : wait) : text !== null ? <Idf text={text} /> : wait}
    </div>
  );
}
