import type { HistoryPoint } from '../lib/nfApi';
import type { UnitMode } from '../lib/units';
import { formatTemp } from '../lib/units';

export type SimPoint = { t: number; c: number };

type Props = {
  benchLabel: string;
  benchHistory: HistoryPoint[];
  simTrace: SimPoint[];
  unit: UnitMode;
  visible: boolean;
};

export function CompareChart({ benchLabel, benchHistory, simTrace, unit, visible }: Props) {
  if (!visible) return null;
  const w = 280;
  const h = 100;
  const pad = 8;
  const all = [...benchHistory.map((p) => p.c), ...simTrace.map((p) => p.c)].filter(Number.isFinite);
  if (!all.length && !simTrace.length) {
    return (
      <ChartShell>
        <div style={{ fontSize: 10, color: 'var(--muted)' }}>Live bench vs sim · no history yet</div>
      </ChartShell>
    );
  }
  const min = Math.min(...all, 18);
  const max = Math.max(...all, 24);
  const t0 = Math.min(
    ...benchHistory.map((p) => p.t).filter(Number.isFinite),
    ...simTrace.map((p) => p.t).filter(Number.isFinite),
    Date.now() - 7 * 86400000,
  );
  const t1 = Math.max(...benchHistory.map((p) => p.t), ...simTrace.map((p) => p.t), Date.now());
  const x = (t: number) => pad + ((t - t0) / Math.max(1, t1 - t0)) * (w - pad * 2);
  const y = (c: number) => h - pad - ((c - min) / Math.max(0.5, max - min)) * (h - pad * 2);
  const benchPath = benchHistory
    .filter((p) => Number.isFinite(p.t) && Number.isFinite(p.c))
    .map((p, i) => `${i ? 'L' : 'M'}${x(p.t).toFixed(1)},${y(p.c).toFixed(1)}`)
    .join(' ');
  const simPath = simTrace
    .filter((p) => Number.isFinite(p.t) && Number.isFinite(p.c))
    .map((p, i) => `${i ? 'L' : 'M'}${x(p.t).toFixed(1)},${y(p.c).toFixed(1)}`)
    .join(' ');

  return (
    <ChartShell>
      <div style={{ fontSize: 10, color: 'var(--muted)', marginBottom: 4 }}>
        Live bench vs sim · demo comparison
      </div>
      <svg width={w} height={h} style={{ display: 'block' }}>
        <rect x={0} y={0} width={w} height={h} fill="#111820" rx={4} />
        {benchPath && <path d={benchPath} fill="none" stroke="#e5a84b" strokeWidth={1.5} />}
        {simPath && <path d={simPath} fill="none" stroke="#3dba9d" strokeWidth={1.5} />}
      </svg>
      <div style={{ display: 'flex', gap: 10, fontSize: 9, marginTop: 4 }}>
        <span style={{ color: '#e5a84b' }}>■ {benchLabel}</span>
        <span style={{ color: '#3dba9d' }}>■ BOPTEST sim</span>
        {simTrace.length > 0 && (
          <span style={{ color: 'var(--muted)' }}>last {formatTemp(simTrace[simTrace.length - 1]?.c, unit)}</span>
        )}
      </div>
    </ChartShell>
  );
}

function ChartShell({ children }: { children: React.ReactNode }) {
  return (
    <div
      style={{
        position: 'fixed',
        right: 12,
        bottom: 36,
        zIndex: 20,
        background: 'rgba(21,28,38,.92)',
        border: '1px solid var(--line)',
        borderRadius: 8,
        padding: '8px 10px',
        maxWidth: 300,
      }}
    >
      {children}
    </div>
  );
}