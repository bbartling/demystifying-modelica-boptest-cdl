import { useEffect, useState } from 'react';
import { file, json } from './api';
import Year, { kwh, MONTHS } from './Year';

interface Result { state: 'pass' | 'fail' | 'none'; made_up?: boolean; fuel?: string; nmbe?: number; cvrmse?: number; limits: { nmbe_pct: number; cvrmse_pct: number }; bills?: number[] | null; model?: number[] | null; before?: number[] | null }

/** One of the two numbers of Guideline 14 on its scale: inside of the green part it passes. */
function Gauge({ name, says, value, limit }: { name: string; says: string; value: number; limit: number }) {
  const ok = Math.abs(value) <= limit, at = Math.min(100, (Math.abs(value) / (limit * 2)) * 100);
  return (
    <section className="gauge" data-ok={ok || undefined}>
      <h3>{name}</h3><p className="big">{Math.abs(value).toFixed(1)}%</p>
      <div className="bar" role="img" aria-label={`${Math.abs(value).toFixed(1)} percent, the limit is ${limit} percent`}><i /><b style={{ left: `${at}%` }} /><span>Limit {limit}%</span></div>
      <p className="soft">{says}</p>
    </section>
  );
}

/** Bills and model side by side, month by month. */
function Months({ bills, model, before }: { bills: number[]; model: number[]; before: number[] | null }) {
  const [on, setOn] = useState<number | null>(null), W = 1080, H = 300, top = Math.max(...bills, ...model, ...(before ?? [])) * 1.06, y = (v: number) => H - (v / top) * H, slot = W / bills.length, bar = Math.min(26, slot * 0.3);
  const nice = [250, 500, 1000, 2000, 5000, 10000, 20000, 50000, 100000, 200000, 500000].find((s) => top / s <= 5) ?? top / 4, lines = Array.from({ length: Math.floor(top / nice) }, (_, i) => (i + 1) * nice);
  const column = (x: number, v: number) => { const h = Math.max(0, H - y(v)), r = Math.min(4, h); return `M${x} ${H}V${y(v) + r}Q${x} ${y(v)} ${x + r} ${y(v)}H${x + bar - r}Q${x + bar} ${y(v)} ${x + bar} ${y(v) + r}V${H}Z`; };
  return (
    <figure className="months">
      <figcaption><span><i className="bill" />Bills</span><span><i className="sim" />EnergyPlus</span>{before && <span><i className="old" />Before calibration</span>}<em>kWh a month</em></figcaption>
      <div className="plot" onPointerLeave={() => setOn(null)}>
        <svg viewBox={`-56 -6 ${W + 60} ${H + 34}`} role="img" aria-label="Bills and EnergyPlus by month">
          {lines.map((v) => <g key={v}><path d={`M0 ${y(v)}H${W}`} className="grid" /><text x="-10" y={y(v) + 5} textAnchor="end">{kwh(v)}</text></g>)}
          {bills.map((b, i) => { const x = i * slot + slot / 2; return (
            <g key={i} onPointerEnter={() => setOn(i)} onClick={() => setOn(i)}>
              <rect x={i * slot} y={-6} width={slot} height={H + 30} className="hit" data-on={on === i || undefined} />
              <path d={column(x - bar - 1, b)} className="bill" /><path d={column(x + 1, model[i])} className="sim" />
              {before && <path d={`M${x - bar - 5} ${y(before[i])}H${x + bar + 5}`} className="old" />}
              <text x={x} y={H + 23} textAnchor="middle">{MONTHS[i]}</text>
            </g>
          ); })}
          <path d={`M0 ${H}H${W}`} className="base" />
        </svg>
        {on !== null && <div className="bubble" style={{ left: `${((on + 0.5) * slot + 56) / (W + 60) * 100}%` }}><b>{MONTHS[on]}</b><span>Bill {kwh(bills[on])}</span><span>EnergyPlus {kwh(model[on])}</span><span>{((model[on] / bills[on] - 1) * 100).toFixed(1).replace('-', '\u2212')}%</span></div>}
      </div>
    </figure>
  );
}

function Hand({ ready }: { ready: boolean }) {
  const [busy, setBusy] = useState(false), [error, setError] = useState(''), [step, setStep] = useState(10);
  const save = async () => {
    setBusy(true); setError('');
    try {
      const url = URL.createObjectURL(await file(`/api/pages/building-file?step_minutes=${step}`)), a = Object.assign(document.createElement('a'), { href: url, download: 'building.json' });
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 5000);
    } catch (e) { setError((e as Error).message); }
    setBusy(false);
  };
  return <section className="hand" data-ready={ready || undefined}><div><h3>{ready ? 'Ready for the IoT edge' : 'Building file for the IoT edge'}</h3><p className="soft">3D model, schematic and point list in one file. The IDF stays here. Relays always follow at once; the time step is only for EnergyPlus beside them.</p>{error && <p role="alert">{error}</p>}</div><label>Time step on the edge<select value={step} onChange={(e) => setStep(Number(e.target.value))}>{[1, 5, 10, 15, 30].map((n) => <option key={n} value={n}>{n === 1 ? '1 minute' : `${n} minutes`}</option>)}</select></label><button onClick={save} disabled={busy}>{busy ? 'Packing…' : 'Download'}</button></section>;
}

export default function Bills({ sha256 }: { sha256: string }) {
  const [r, setR] = useState<Result | null>(null), [error, setError] = useState(''), [old, setOld] = useState(false);
  useEffect(() => { json<Result>('/api/pages/guideline14').then(setR, (e) => setError(e.message)); }, []);
  if (error) return <div className="center"><p>{error}</p></div>;
  if (!r) return <div className="center"><div className="dots" /></div>;
  if (r.state === 'none') return <div className="sheet bills"><header className="result"><span className="badge" aria-hidden="true">?</span><div><h2>No bills yet</h2><p>Give the AI agent 12 months of utility bills. It calibrates the model, and the result shows here.</p></div></header><Year sha256={sha256} /><Hand ready={false} /></div>;
  const pass = r.state === 'pass';
  return (
    <div className="sheet bills">
      <header className="result" data-state={r.state}><span className="badge" aria-hidden="true">{pass ? '✓' : '✕'}</span><div><h2>{pass ? 'Calibrated' : 'Not calibrated yet'}</h2><p>{pass ? 'EnergyPlus matches the bills within ASHRAE Guideline 14.' : 'EnergyPlus is too far from the bills for ASHRAE Guideline 14.'}{r.made_up && <em>Example bills</em>}</p></div></header>
      <div className="gauges"><Gauge name="Whole year" says="How far the yearly total is off (NMBE)" value={r.nmbe!} limit={r.limits.nmbe_pct} /><Gauge name="Month to month" says="How much single months are off (CVRMSE)" value={r.cvrmse!} limit={r.limits.cvrmse_pct} /></div>
      {r.bills && r.model && <Months bills={r.bills} model={r.model} before={old && r.before ? r.before : null} />}
      {r.before && <label className="check"><input type="checkbox" checked={old} onChange={(e) => setOld(e.target.checked)} />Show before calibration</label>}
      {r.bills && r.model && <details className="fold"><summary>Numbers by month</summary><table><thead><tr><th>Month</th><th>Bill, kWh</th><th>EnergyPlus, kWh</th><th>Off by</th></tr></thead><tbody>{r.bills.map((b, i) => <tr key={i}><td>{MONTHS[i]}</td><td>{kwh(b)}</td><td>{kwh(r.model![i])}</td><td>{((r.model![i] / b - 1) * 100).toFixed(1).replace('-', '\u2212')}%</td></tr>)}</tbody></table></details>}
      <Year sha256={sha256} />
      <Hand ready={pass} />
    </div>
  );
}
