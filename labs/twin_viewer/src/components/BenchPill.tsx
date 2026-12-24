import { formatTemp, type UnitMode } from '../lib/units';

type Props = {
  name: string;
  benchC: number | null;
  twinC: number | null;
  unit: UnitMode;
  visible: boolean;
};

export function BenchPill({ name, benchC, twinC, unit, visible }: Props) {
  if (!visible) return null;
  const delta =
    benchC !== null && twinC !== null && Number.isFinite(benchC) && Number.isFinite(twinC)
      ? benchC - twinC
      : null;
  return (
    <div
      style={{
        position: 'fixed',
        top: 'calc(var(--header) + 8px)',
        right: 12,
        zIndex: 20,
        background: 'rgba(21,28,38,.92)',
        border: '1px solid #e5a84b',
        borderRadius: 999,
        padding: '4px 12px',
        fontSize: 11,
        display: 'flex',
        gap: 10,
        alignItems: 'center',
      }}
    >
      <span style={{ color: '#e5a84b', fontWeight: 600 }}>{name}</span>
      <span>{formatTemp(benchC, unit)}</span>
      <span style={{ color: 'var(--muted)' }}>Δ</span>
      <span>{delta !== null ? `${delta >= 0 ? '+' : ''}${(unit === 'F' ? delta * (9 / 5) : delta).toFixed(1)}${unit === 'F' ? '°F' : ' K'}` : '—'}</span>
    </div>
  );
}