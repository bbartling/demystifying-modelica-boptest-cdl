import { useEffect, useMemo, useRef, useState } from 'react';
import './vav.css';

export type VavRow = { minute: number; zoneA: number; zoneB: number; flowA: number; flowB: number; sat: number; outdoor: number };
type Props = { rows: VavRow[]; date: string; source: string };
type Zone = 'A' | 'B';
const colors = { A: '#51d8eb', B: '#f6bb62' };
const fmt = (n: number | undefined, digits = 1) => n != null && Number.isFinite(n) ? n.toFixed(digits) : '—';
const hasAirflow = (r: VavRow) => Number.isFinite(r.flowA) && Number.isFinite(r.flowB) && r.flowA + r.flowB > 0.000001;
const time = (minute: number) => {
  const m = Math.max(0, Math.floor(minute));
  return String(Math.floor(m / 60)).padStart(2, '0') + ':' + String(m % 60).padStart(2, '0');
};

function Schematic({ zone, setZone, row }: { zone: Zone; setZone: (z: Zone) => void; row: VavRow }) {
  return <><svg className="vav-schematic vav-schematic-wide" viewBox="0 0 760 272" role="group" aria-label="Shared air handling unit and two VAV terminals">
    <defs>
      <pattern id="vav-grid" width="18" height="18" patternUnits="userSpaceOnUse"><path d="M18 0H0V18" fill="none" stroke="#26394a" strokeWidth=".6" /></pattern>
      <marker id="vav-arrow" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="5" markerHeight="5" orient="auto-start-reverse"><path d="M0 0L10 5 0 10Z" fill="#58cfe2" /></marker>
    </defs>
    <rect width="760" height="272" fill="url(#vav-grid)" />
    <g className="vav-duct">
      <path d="M20 136H69 M238 136H325V66H397 M325 136V207H397 M562 66H704 M562 207H704" />
    </g>
    <g className="vav-air">
      {hasAirflow(row) && <path d="M20 136H69 M238 136H325" />}
      {row.flowA > 0.000001 && <path d="M325 136V66H397 M562 66H704" />}
      {row.flowB > 0.000001 && <path d="M325 136V207H397 M562 207H704" />}
    </g>
    <g className="vav-machine">
      <rect x="69" y="91" width="169" height="90" rx="9" />
      <path d="M122 100V171 M174 100V171" stroke="#385367" />
      <path d="M81 111L108 123 81 135 108 147 81 159" fill="none" stroke="#65cce0" strokeWidth="2" />
      <circle cx="148" cy="136" r="17" fill="#152c3c" stroke="#70d3e2" />
      <path d="M148 136q-17-14 0-15q10 1 0 15q17-1 12 10q-5 9-12-10q-5 17-14 9q-5-9 14-9" fill="#70d3e2" />
      <path d="M189 111q24 7 0 16t0 16t0 16" fill="none" stroke="#65cce0" strokeWidth="2" />
    </g>
    <g className="vav-svg-label">
      <text x="8" y="112">Mixed air</text>
      <text x="153" y="78" textAnchor="middle" className="vav-svg-title">Shared AHU</text>
      <text x="148" y="197" textAnchor="middle">Supply fan</text>
      <text x="280" y="120" textAnchor="middle">Supply</text>
      <text x="280" y="157" textAnchor="middle">{hasAirflow(row) ? fmt(row.sat) + ' °C' : 'No flow'}</text>
    </g>
    {(['A', 'B'] as const).map((z, i) => {
      const y = i ? 207 : 66;
      return <g key={z} className="vav-select" role="button" tabIndex={0} aria-label={'Select zone ' + z} aria-pressed={zone === z}
        onClick={() => setZone(z)} onKeyDown={e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); setZone(z); } }}>
        <rect x="397" y={y - 31} width="345" height="62" fill="transparent" />
        <rect x="397" y={y - 31} width="165" height="62" rx="9" fill="#142536" stroke={colors[z]} strokeWidth={zone === z ? 2.5 : 1} />
        <path d={`M414 ${y + 13}l24 -26 M414 ${y - 13}l24 26`} stroke={colors[z]} strokeWidth="2" />
        <path d={`M454 ${y - 13}q24 6 0 13t0 13`} fill="none" stroke="#f6bb62" strokeWidth="2" />
        <text x="503" y={y - 4} style={{fill: colors[z]}} className="vav-svg-title">VAV {z}</text>
        <text x="503" y={y + 13} className="vav-svg-label">Reheat</text>
        <rect x="638" y={y - 25} width="104" height="50" rx="8" fill="#112232" stroke={colors[z]} />
        <text x="690" y={y - 5} textAnchor="middle" style={{fill: colors[z]}} className="vav-svg-title">Zone {z}</text>
        <text x="690" y={y + 13} textAnchor="middle" className="vav-svg-label">{fmt(z === 'A' ? row.flowA : row.flowB, 2)} kg/s</text>
      </g>;
    })}
  </svg>
  <svg className="vav-schematic vav-schematic-compact" viewBox="0 0 340 300" role="group" aria-label="Shared air handling unit and two VAV terminals">
    <g className="vav-duct"><path d="M170 91V133H83V173 M170 133H257V173" /></g>
    <g className="vav-air">
      {hasAirflow(row) && <path d="M170 91V133" />}
      {row.flowA > .000001 && <path d="M170 133H83V173" />}
      {row.flowB > .000001 && <path d="M170 133H257V173" />}
    </g>
    <rect x="89" y="20" width="162" height="71" rx="9" fill="#152c3c" stroke="#537386" />
    <circle cx="115" cy="49" r="14" fill="#152c3c" stroke="#70d3e2" />
    <path d="M115 49q-14-11 0-12q8 1 0 12q14-1 10 8q-4 7-10-8q-4 14-11 7q-4-7 11-7" fill="#70d3e2" />
    <text x="138" y="46" className="vav-compact-title">Shared AHU</text>
    <text x="138" y="65" className="vav-compact-label">Supply fan</text>
    <text x="179" y="111" className="vav-compact-label">{hasAirflow(row) ? fmt(row.sat) + ' °C' : 'No flow'}</text>
    {(['A','B'] as const).map((z, n) => {
      const x = n ? 257 : 83;
      return <g key={z} className="vav-select" role="button" tabIndex={0} aria-label={'Select zone ' + z} aria-pressed={zone === z}
        onClick={() => setZone(z)} onKeyDown={e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); setZone(z); } }}>
        <rect x={x-71} y="173" width="142" height="110" rx="9" fill="#142536" stroke={colors[z]} strokeWidth={zone === z ? 2.5 : 1} />
        <text x={x} y="197" textAnchor="middle" className="vav-compact-title" style={{fill: colors[z]}}>VAV {z}</text>
        <path d={`M${x-29} 213l15 14 m-15 0 15-14 M${x+2} 213q20 4 0 7t0 7`} fill="none" stroke="#f6bb62" strokeWidth="2" />
        <text x={x+36} y="224" className="vav-compact-label" textAnchor="middle">Heat</text>
        <text x={x} y="249" textAnchor="middle" className="vav-compact-title" style={{fill: colors[z]}}>Zone {z}</text>
        <text x={x} y="269" textAnchor="middle" className="vav-compact-label">{fmt(z === 'A' ? row.flowA : row.flowB, 2)} kg/s</text>
      </g>;
    })}
  </svg></>;
}

type P = [number, number];
function project(x: number, y: number, z: number): P { return [116 + x - .8 * y, 85 + .40 * x + .45 * y - z]; }
const polygon = (points: P[]) => points.map(p => p.join(',')).join(' ');
function Rooms({ zone, setZone, row }: { zone: Zone; setZone: (z: Zone) => void; row: VavRow }) {
  const face = (coords: [number, number, number][]) => polygon(coords.map(p => project(...p)));
  return <svg className="vav-rooms" viewBox="0 0 490 285" role="group" aria-label="Isometric view of adjacent thermal zones">
    {(['A', 'B'] as const).map((z, i) => {
      const a = i * 155, b = a + 155, d = 124, h = 47, c = colors[z];
      return <g key={z} className="vav-select" role="button" tabIndex={0} aria-label={'Select room ' + z} aria-pressed={zone === z}
        onClick={() => setZone(z)} onKeyDown={e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); setZone(z); } }}>
        <polygon points={face([[a,0,0],[b,0,0],[b,0,h],[a,0,h]])} fill={zone === z ? '#214557' : '#1a3447'} stroke="#517083" />
        <polygon points={face([[a,0,0],[a,d,0],[a,d,h],[a,0,h]])} fill="#172f40" stroke="#517083" />
        <polygon points={face([[a,0,0],[b,0,0],[b,d,0],[a,d,0]])} fill={zone === z ? c + '36' : c + '19'} stroke={c} strokeWidth={zone === z ? 2 : 1} />
        {[.25,.5,.75].map(t => <polyline key={t} points={polygon([project(a + 155*t,0,0),project(a + 155*t,d,0)])} stroke="#587182" strokeWidth=".7" fill="none" />)}
        {[.33,.66].map(t => <polyline key={t} points={polygon([project(a,d*t,0),project(b,d*t,0)])} stroke="#587182" strokeWidth=".7" fill="none" />)}
      </g>;
    })}
    {(['A','B'] as const).map((z, i) => {
      const label = project(i * 155 + 77.5, 62, 0);
      return <g key={z} pointerEvents="none" aria-hidden="true">
        <rect x={label[0]-43} y={label[1]-21} width="86" height="43" rx="6" fill="#091522" stroke={colors[z]} />
        <text x={label[0]} y={label[1]-4} textAnchor="middle" fill={colors[z]} fontSize="14" fontWeight="700">Zone {z}</text>
        <text x={label[0]} y={label[1]+13} textAnchor="middle" fill="#e5edf6" fontSize="14">{fmt(z === 'A' ? row.zoneA : row.zoneB)} °C</text>
      </g>;
    })}
  </svg>;
}

function Trend({ rows, index, setIndex, zone, metric, setMetric }: {
  rows: VavRow[]; index: number; setIndex: (n: number) => void; zone: Zone;
  metric: 'temperature' | 'flow'; setMetric: (m: 'temperature' | 'flow') => void;
}) {
  const chartRef = useRef<SVGSVGElement>(null);
  const [width, setWidth] = useState(760);
  useEffect(() => {
    const svg = chartRef.current;
    if (!svg) return;
    const resize = () => setWidth(Math.max(260, Math.round(svg.getBoundingClientRect().width)));
    resize();
    const observer = new ResizeObserver(resize);
    observer.observe(svg);
    return () => observer.disconnect();
  }, []);
  const keys = metric === 'temperature' ? ['zoneA', 'zoneB'] as const : ['flowA', 'flowB'] as const;
  const { min, max, left, right, top, bottom, firstMinute, span, x, y, paths } = useMemo(() => {
    const ks = metric === 'temperature' ? ['zoneA', 'zoneB'] as const : ['flowA', 'flowB'] as const;
    const vals = rows.flatMap(r => [r[ks[0]], r[ks[1]]]).filter(Number.isFinite);
    const low = vals.length ? Math.min(...vals) : 0, high = vals.length ? Math.max(...vals) : 1;
    const pad = Math.max((high-low)*.12, metric === 'flow' ? .03 : .5);
    const min = low-pad, max = high+pad;
    const left = 46, right = width-15, top = 14, bottom = 164;
    const firstMinute = Math.floor(rows[0].minute/60)*60;
    const span = Math.max(60, Math.ceil(rows[rows.length-1].minute/60)*60-firstMinute);
    const x = (i: number) => left + (right-left) * (rows[i].minute-firstMinute) / span;
    const y = (v: number) => bottom - (v-min)/(max-min)*(bottom-top);
    const paths = ks.map(k => rows.map((r,i) => Number.isFinite(r[k]) ? `${i === 0 || !Number.isFinite(rows[i-1][k]) ? 'M' : 'L'}${x(i).toFixed(1)} ${y(r[k]).toFixed(1)}` : '').join(' '));
    return { min, max, left, right, top, bottom, firstMinute, span, x, y, paths };
  }, [rows, metric, width]);
  return <section className="vav-card vav-trend">
    <div className="vav-card-head"><div><div className="vav-eyebrow">Time series</div><h2>Zone trends</h2></div>
      <div className="vav-tabs" aria-label="Trend measurement">
        <button aria-pressed={metric === 'temperature'} onClick={() => setMetric('temperature')}>Temperature</button>
        <button aria-pressed={metric === 'flow'} onClick={() => setMetric('flow')}>Airflow</button>
      </div>
    </div>
    <svg ref={chartRef} viewBox={`0 0 ${width} 198`} className="vav-chart" role="img" aria-label={`Simulated zone ${metric} over time`}
      onPointerDown={e => {
        const box = e.currentTarget.getBoundingClientRect();
        const px = (e.clientX-box.left)/box.width*width;
        const minute = firstMinute + (px-left)/(right-left)*span;
        let nearest = 0;
        for (let j = 1; j < rows.length; j++) if (Math.abs(rows[j].minute-minute) < Math.abs(rows[nearest].minute-minute)) nearest = j;
        setIndex(nearest);
      }}>
      {[0,1,2,3,4].map(i => {
        const v = min+(max-min)*i/4, yy = y(v);
        return <g key={i}><line x1={left} x2={right} y1={yy} y2={yy} stroke="#2a4052" />
          <text x={left-8} y={yy+4} textAnchor="end" fill="#9bb0bf" fontSize="11">{fmt(v, metric === 'flow' ? 2 : 1)}</text></g>;
      })}
      {(['A','B'] as const).map((z,i) => <path key={z} d={paths[i]} fill="none" stroke={colors[z]} strokeWidth={zone === z ? 2.8 : 1.7} opacity={zone === z ? 1 : .75} />)}
      <line x1={x(index)} x2={x(index)} y1={top} y2={bottom} stroke="#d9e5ed" strokeDasharray="4 4" />
      {(['A','B'] as const).map((z,i) => Number.isFinite(rows[index][keys[i]]) && <circle key={z} cx={x(index)} cy={y(rows[index][keys[i]])} r="4.5" fill={colors[z]} stroke="#0c1926" strokeWidth="2" />)}
      {[0,.25,.5,.75,1].map(t => <text key={t} x={left+(right-left)*t} y="187" textAnchor={t === 0 ? 'start' : t === 1 ? 'end' : 'middle'} fill="#9bb0bf" fontSize="11">{time(firstMinute+span*t)}</text>)}
    </svg>
    <div className="vav-legend"><span><i style={{background: colors.A}} />Zone A</span><span><i style={{background: colors.B}} />Zone B</span><span>{metric === 'flow' ? 'kg/s' : '°C'}</span></div>
  </section>;
}

export default function VavReplay({ rows, date, source }: Props) {
  const start = Math.min(719, Math.max(0, rows.length - 1));
  const [index, setIndex] = useState(start);
  const [playing, setPlaying] = useState(false);
  const [zone, setZone] = useState<Zone>('A');
  const [metric, setMetric] = useState<'temperature' | 'flow'>('temperature');
  const i = Math.min(index, Math.max(0, rows.length-1));
  const row = rows[i];
  useEffect(() => { setIndex(start); setPlaying(false); }, [rows, start]);
  useEffect(() => {
    if (!playing || rows.length < 2) return;
    const timer = window.setInterval(() => setIndex(n => Math.min(n+1, rows.length-1)), 140);
    return () => window.clearInterval(timer);
  }, [playing, rows.length]);
  useEffect(() => { if (i >= rows.length-1) setPlaying(false); }, [i, rows.length]);
  const stats = useMemo(() => row ? [
    { label: 'Zone A', value: fmt(row.zoneA), unit: '°C', color: colors.A },
    { label: 'Zone B', value: fmt(row.zoneB), unit: '°C', color: colors.B },
    { label: 'Supply air', value: hasAirflow(row) ? fmt(row.sat) : '—', unit: hasAirflow(row) ? '°C' : 'No flow', color: '#dceaf2' },
    { label: 'Outdoor air', value: fmt(row.outdoor), unit: '°C', color: '#dceaf2' },
  ] : [], [row]);
  if (!row) return <div className="vav-replay"><p>No replay samples available.</p></div>;
  return <main className="vav-replay">
    <header className="vav-header"><div><div className="vav-eyebrow">Building twin / Air systems</div>
      <h1>Two-zone VAV replay</h1><p>Shared air handling unit with terminal reheat</p></div>
      <div className="vav-source"><span className="vav-dot" /> Synthetic EnergyPlus replay <small>{source}</small></div>
    </header>
    <div className="vav-stats">{stats.map(s => <div className="vav-stat" key={s.label}><span>{s.label}</span><strong style={{color:s.color}}>{s.value} <small>{s.unit}</small></strong></div>)}</div>
    <div className="vav-panels">
      <section className="vav-card"><div className="vav-card-head"><div><div className="vav-eyebrow">Air distribution</div><h2>System schematic</h2></div></div>
        <Schematic zone={zone} setZone={setZone} row={row} />
        <p className="vav-caption">Select a terminal to inspect its zone. Supply temperature is upstream of reheat. Symbols show installed equipment.</p>
      </section>
      <section className="vav-card"><div className="vav-card-head"><div><div className="vav-eyebrow">Thermal spaces</div><h2>Zone view</h2></div>
        <div className="vav-tabs">{(['A','B'] as const).map(z => <button key={z} aria-pressed={zone === z} onClick={() => setZone(z)}>Zone {z}</button>)}</div></div>
        <Rooms zone={zone} setZone={setZone} row={row} />
        <div className="vav-detail"><span>Selected zone {zone}</span><span>80 m² · {zone === 'A' ? '500' : '3,500'} W load</span><strong>{fmt(zone === 'A' ? row.flowA : row.flowB, 2)} kg/s</strong></div>
      </section>
    </div>
    <Trend rows={rows} index={i} setIndex={n => { setIndex(n); setPlaying(false); }} zone={zone} metric={metric} setMetric={setMetric} />
    <section className="vav-player" aria-label="Replay controls">
      <button className="vav-play" onClick={() => { if (i >= rows.length-1) setIndex(0); setPlaying(p => !p); }} disabled={rows.length < 2}>{playing ? 'Pause' : 'Play'}</button>
      <div className="vav-scrub"><div><span>{date}</span><strong>{time(row.minute)}</strong></div>
        <input aria-label="Replay time" type="range" min={0} max={rows.length-1} value={i} onChange={e => { setIndex(Number(e.target.value)); setPlaying(false); }} />
      </div>
      <span className="vav-count">{i+1} / {rows.length} samples</span>
    </section>
  </main>;
}
