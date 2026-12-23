import { Html, Line } from '@react-three/drei';
import type { UnitMode } from '../lib/units';
import { formatTemp } from '../lib/units';

type Props = {
  position: [number, number, number];
  anchor: [number, number, number];
  label: string;
  valueC: number | null;
  unit: UnitMode;
  muted?: boolean;
  note?: string;
};

export function Bubble({ position, anchor, label, valueC, unit, muted, note }: Props) {
  return (
    <group>
      <Line points={[anchor, position]} color="#5b9fd4" lineWidth={1} transparent opacity={0.55} />
      <Html position={position} center distanceFactor={14} style={{ pointerEvents: 'none' }}>
        <div
          style={{
            background: 'rgba(21,28,38,.92)',
            border: `1px solid ${muted ? '#3a4555' : '#2a3544'}`,
            borderRadius: 8,
            padding: '4px 8px',
            fontSize: 11,
            color: muted ? '#8b9bb0' : '#e8eef4',
            whiteSpace: 'nowrap',
            boxShadow: '0 4px 16px rgba(0,0,0,.35)',
          }}
        >
          <span style={{ color: '#8b9bb0', marginRight: 6 }}>{label}</span>
          <strong>{formatTemp(valueC, unit)}</strong>
          {note ? <div style={{ fontSize: 9, color: '#6b7a8f', marginTop: 2 }}>{note}</div> : null}
        </div>
      </Html>
    </group>
  );
}