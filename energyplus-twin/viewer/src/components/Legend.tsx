import { rampStops } from '../lib/colors';
import type { UnitMode } from '../lib/units';

export function Legend({ unit, onToggle }: { unit: UnitMode; onToggle: () => void }) {
  const stops = rampStops(-5, 30);
  const grad = stops.map((s) => `${s.c} ${s.pct}%`).join(', ');
  const label = unit === 'C' ? '°C' : '°F';
  return (
    <div
      style={{
        position: 'fixed',
        left: 12,
        bottom: 36,
        zIndex: 20,
        background: 'rgba(21,28,38,.9)',
        border: '1px solid var(--line)',
        borderRadius: 8,
        padding: '6px 10px',
        fontSize: 10,
        color: 'var(--muted)',
      }}
    >
      <LegendBody grad={grad} label={label} unit={unit} onToggle={onToggle} />
    </div>
  );
}

function LegendBody({
  grad,
  label,
  unit,
  onToggle,
}: {
  grad: string;
  label: string;
  unit: UnitMode;
  onToggle: () => void;
}) {
  return (
    <>
      <RampRow grad={grad} />
      <div style={{ display: 'flex', justifyContent: 'space-between', marginTop: 4 }}>
        <span>{unit === 'C' ? '-5' : '23'} {label}</span>
        <button type="button" onClick={onToggle} style={toggleBtn}>
          {unit === 'C' ? 'SI °C' : 'Imperial °F'}
        </button>
        <span>{unit === 'C' ? '30' : '86'} {label}</span>
      </div>
    </>
  );
}

function RampRow({ grad }: { grad: string }) {
  return (
    <div
      style={{
        width: 160,
        height: 8,
        borderRadius: 4,
        background: `linear-gradient(90deg, ${grad})`,
      }}
    />
  );
}

const toggleBtn: React.CSSProperties = {
  background: 'transparent',
  border: '1px solid var(--line)',
  borderRadius: 4,
  color: 'var(--text)',
  fontSize: 10,
  padding: '2px 6px',
  cursor: 'pointer',
};