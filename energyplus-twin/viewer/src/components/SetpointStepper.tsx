import { useState } from 'react';
import { fromUnit, stepSetpoint, toUnit } from '../lib/setpoints';
import type { UnitMode } from '../lib/units';

type Props = {
  id: string;
  label: string;
  valueC: number;
  unit: UnitMode;
  color: string;
  large?: boolean;
  disabled?: boolean;
  onChange: (c: number) => void;
};

/** − value + with a typed value in the unit on screen. */
export function SetpointStepper({ id, label, valueC, unit, color, large, disabled, onChange }: Props) {
  const [draft, setDraft] = useState<string | null>(null);
  const commit = () => {
    if (draft !== null && draft.trim() !== '' && Number.isFinite(Number(draft))) onChange(fromUnit(Number(draft), unit));
    setDraft(null);
  };
  const size = large ? 34 : 24;
  const button: React.CSSProperties = {
    width: size,
    height: size,
    borderRadius: 6,
    border: `1px solid ${color}`,
    background: 'var(--panel)',
    color,
    fontSize: large ? 20 : 15,
    lineHeight: 1,
    cursor: 'pointer',
    padding: 0,
  };
  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: large ? 8 : 4 }}>
      <span style={{ color: 'var(--muted)', width: large ? 58 : undefined, fontSize: 12, textAlign: 'left', whiteSpace: 'nowrap' }}>{label}</span>
      <button type="button" style={button} disabled={disabled} aria-label={`${label} down`} data-testid={`${id}-down`} onClick={() => onChange(stepSetpoint(valueC, -1, unit))}>
        −
      </button>
      <input
        aria-label={`${label} in °${unit}`}
        data-testid={id}
        inputMode="decimal"
        value={draft ?? toUnit(valueC, unit).toFixed(1)}
        onChange={(e) => setDraft(e.target.value)}
        onBlur={commit}
        disabled={disabled}
        onKeyDown={(e) => {
          if (e.key === 'Enter') e.currentTarget.blur();
          if (e.key === 'Escape') setDraft(null);
        }}
        style={{
          width: large ? 66 : 46,
          textAlign: 'center',
          background: 'var(--panel)',
          border: '1px solid var(--line)',
          borderRadius: 6,
          color: 'var(--text)',
          fontSize: large ? 22 : 13,
          fontWeight: 600,
          padding: large ? '3px 2px' : '3px 2px',
        }}
      />
      <span style={{ color: 'var(--muted)', fontSize: 12 }}>°{unit}</span>
      <button type="button" style={button} disabled={disabled} aria-label={`${label} up`} data-testid={`${id}-up`} onClick={() => onChange(stepSetpoint(valueC, 1, unit))}>
        +
      </button>
    </div>
  );
}
