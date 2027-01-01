import type { Minute } from './link';

/** Sensor and model on one line of time. The sensor is the strong line. */
export default function Duo({ rows, height = 90 }: { rows: Minute[]; height?: number }) {
  const W = 600, both = rows.flatMap((r) => [r.measured, r.simulated]).filter((v): v is number => v !== null);
  if (both.length < 3) return null;
  const mid = (Math.min(...both) + Math.max(...both)) / 2, half = Math.max(1, (Math.max(...both) - Math.min(...both)) * 0.6);
  const t0 = Date.parse(rows[0].target), span = Math.max(60000, Date.parse(rows[rows.length - 1].target) - t0);
  const path = (key: 'measured' | 'simulated') => rows.map((r, i) => (r[key] === null ? '' : `${i && rows[i - 1][key] !== null ? 'L' : 'M'}${(((Date.parse(r.target) - t0) / span) * W).toFixed(1)} ${(height / 2 - ((r[key]! - mid) / half) * (height / 2)).toFixed(1)}`)).join('');
  return (
    <svg className="duo" viewBox={`0 0 ${W} ${height}`} preserveAspectRatio="none" role="img" aria-label="Sensor and model over the last hours">
      <path className="model" d={path('simulated')} vectorEffect="non-scaling-stroke" />
      <path className="sensor" d={path('measured')} vectorEffect="non-scaling-stroke" />
    </svg>
  );
}
