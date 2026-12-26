/**
 * Flat drawing of the heating unit, driven only by simulator values.
 *
 * The fan wheel, coil frame, copper bends and the heating / cooling signs are adapted from the flat symbols of
 * kelva-bms by Justin Scott (https://github.com/jscott3201/kelva-bms), commit 6b964c74da3cd611cde66a46a4959e43a37660fd:
 *   web/part-kit/air/symbols/fan.svg, heating_coil.svg and cooling_coil.svg
 * Copyright (c) 2026 Aionforge Labs Inc. Used under the MIT license (the project is MIT OR Apache-2.0);
 * text in public/licenses/kelva-bms-MIT.txt.
 * Changed here: recoloured for a dark page, simplified, put in one casing, and animated.
 */
import type { FanState } from '../lib/session';

type Props = {
  active: boolean;
  call: 'heat' | 'cool' | 'none' | null;
  hpKw: number | null;
  fan: FanState | null;
  fanBusy: boolean;
  /** A fan command that no BOPTEST step has used yet. */
  fanPending: boolean;
  onFan: (command: 'auto' | 'on') => void;
};

const FULL_KW = 3; // the heat pump of this test case draws about 3 kW at full load
const line = '#5b6b7a';
const BLADES =
  'M90.42 78.21Q100.17 83.73 95.76 108.61Q99.55 87.12 90.42 81.79ZM86.79 91.76Q90.71 102.25 71.34 118.48Q88.06 104.45 84.5 94.5ZM75.31 99.8Q71.56 110.36 46.3 110.34Q68.12 110.34 71.79 100.42ZM61.34 98.58Q51.68 104.26 32.34 88Q49.05 102.03 58.24 96.79ZM51.42 88.66Q40.37 86.81 36.01 61.93Q39.79 83.42 50.2 85.31ZM50.2 74.69Q42.93 66.18 55.58 44.3Q44.66 63.2 51.42 71.34ZM58.24 63.21Q58.15 52.01 81.9 43.38Q61.39 50.84 61.34 61.42ZM71.79 59.58Q78.91 50.94 102.65 59.6Q82.15 52.13 75.31 60.2ZM84.5 65.5Q95.51 63.47 108.13 85.36Q97.22 66.46 86.79 68.24Z';
const BENDS = [41, 59, 77, 95, 113].map((y) => `M37 ${y}L23 ${y + 8}`).join('');

export function Coil({ x, color, strength, sign }: { x: number; color: string; strength: number; sign: string }) {
  return (
    <g transform={`translate(${x} 0)`}>
      <rect x="13" y="20" width="34" height="120" fill="#aeb9c2" stroke={line} strokeWidth="1.5" />
      <rect x="18" y="27" width="24" height="106" fill="#dfe5ea" stroke={line} strokeWidth="0.8" />
      {strength > 0 && <rect x="8" y="16" width="44" height="128" rx="6" fill={color} opacity={0.25 + 0.45 * strength} filter="url(#unit-glow)" />}
      {strength > 0 && <rect x="18" y="27" width="24" height="106" fill={color} opacity={0.35 + 0.5 * strength} />}
      <path d={BENDS} fill="none" stroke={line} strokeWidth="6" strokeLinejoin="round" />
      <path d={BENDS} fill="none" stroke={strength > 0 ? color : '#c98a62'} strokeWidth="3.6" strokeLinejoin="round" />
      <circle cx="30" cy="9.5" r="7.5" fill={strength > 0 ? color : '#3a4555'} />
      <path d={sign} fill="none" stroke="#fff" strokeWidth="2" strokeLinecap="round" />
    </g>
  );
}

export function FanWheel({ turning }: { turning: boolean }) {
  return (
    <>
      <g data-testid="fan-wheel" data-turning={turning} className={turning ? 'twin-fan' : undefined}>
        <circle cx="70" cy="80" r="41.5" fill="#a9bccb" stroke={line} strokeWidth="1.5" />
        <circle cx="70" cy="80" r="39.3" fill="none" stroke={line} strokeWidth="0.7" />
        <path d={BLADES} fill="#f7f9fa" stroke={line} strokeWidth="1.1" strokeLinejoin="round" />
        <circle cx="70" cy="80" r="18.5" fill="#e9edf0" stroke={line} />
        <circle cx="70" cy="80" r="9" fill="#74879a" stroke={line} strokeWidth="1.2" />
        <path d="M70 76.58V71" fill="none" stroke={line} strokeWidth="1.6" />
      </g>
      <circle cx="70" cy="80" r="47" fill="none" stroke={turning ? 'var(--ok)' : line} strokeWidth="3" />
    </>
  );
}

/** Fan, heating coil and cooling coil. heat and cool run from 0 (off) to 1 (full load). */
export function UnitDrawing({ turning, heat, cool }: { turning: boolean; heat: number; cool: number }) {
  return (
    <svg viewBox="0 0 268 160" width="100%" role="img" aria-label="Fan, heating coil and cooling indicator" style={{ display: 'block', margin: '6px 0' }}>
      <defs>
        <filter id="unit-glow" x="-60%" y="-20%" width="220%" height="140%">
          <feGaussianBlur stdDeviation="6" />
        </filter>
      </defs>
      <rect x="1" y="1" width="266" height="158" rx="8" fill="var(--sch-cabinet)" stroke={line} strokeWidth="1.5" />
      <FanWheel turning={turning} />
      <g data-testid="heat-coil" data-on={heat > 0}>
        <Coil x={134} color="#ff6a2b" strength={heat} sign="M26 9.5H34M30 5.5V13.5" />
      </g>
      <g data-testid="cool-coil" data-on={cool > 0}>
        <Coil x={198} color="#3b9be8" strength={cool} sign="M26 9.5H34" />
      </g>
    </svg>
  );
}

export function UnitWidget({ active, call, hpKw, fan, fanBusy, fanPending, onFan }: Props) {
  const heat = active && hpKw !== null && hpKw > 0.01 ? Math.min(1, hpKw / FULL_KW) : 0;
  const cooling = active && call === 'cool';
  const turning = active && fan?.on === true;
  const known = active && fan?.supported && fan.on !== null && fan.on !== undefined;
  const manual = active && fan?.command === 'on';
  return (
    <section data-testid="unit" style={shell}>
      <div style={{ display: 'flex', alignItems: 'baseline', gap: 8 }}>
        <strong>Heating unit</strong>
        <span style={{ color: 'var(--muted)', fontSize: 10 }}>air-source heat pump</span>
      </div>
      <UnitDrawing turning={turning} heat={heat} cool={cooling ? 0.7 : 0} />
      <Row name="Fan" value={!active ? 'off' : !known ? 'no reading' : `${fan?.on ? 'ON' : 'OFF'}${fan?.power_w != null ? ` · ${Math.round(fan.power_w)} W` : ''}`} color={turning ? 'var(--ok)' : undefined} testid="fan-value" />
      <Row name="Heating" value={!active ? 'off' : hpKw === null ? 'no reading' : heat > 0 ? `${hpKw.toFixed(2)} kW` : call === 'heat' ? 'called, not running yet' : 'off'} color={heat > 0 ? 'var(--call-heat)' : undefined} testid="heat-value" />
      <Row name="Cooling" value={cooling ? 'called, no cooling here' : 'no call'} color={cooling ? 'var(--call-cool)' : undefined} testid="cool-value" />
      {fan?.supported ? (
        <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginTop: 8 }}>
          <div role="group" aria-label="Fan" style={{ display: 'flex', border: '1px solid var(--line)', borderRadius: 6, overflow: 'hidden' }}>
            {(['auto', 'on'] as const).map((c) => {
              const chosen = active && (c === 'on') === manual;
              return (
                <button
                  key={c}
                  type="button"
                  data-testid={`fan-${c}`}
                  aria-pressed={chosen}
                  disabled={!active || fanBusy}
                  onClick={() => onFan(c)}
                  style={{ border: 0, padding: '5px 10px', font: 'inherit', whiteSpace: 'nowrap', cursor: active ? 'pointer' : 'not-allowed', background: chosen ? 'var(--accent)' : 'transparent', color: chosen ? 'var(--start-fg)' : 'var(--text)', opacity: active ? 1 : 0.5 }}
                >
                  {c === 'auto' ? 'Fan auto' : 'Fan on'}
                </button>
              );
            })}
          </div>
          <span data-testid="fan-state" style={{ fontSize: 10, color: fanPending ? 'var(--warn)' : 'var(--muted)' }}>
            {!active ? 'after Start' : fanBusy ? 'sending…' : fanPending ? 'sent, used at the next step' : manual ? 'held on by you' : 'follows the heat pump'}
          </span>
        </div>
      ) : (
        <div data-testid="fan-state" style={{ marginTop: 8, fontSize: 10, color: 'var(--muted)' }}>
          {active ? 'No fan control in this version of the test case.' : 'Fan control appears after Start.'}
        </div>
      )}
      <div style={{ marginTop: 7, fontSize: 9.5, lineHeight: 1.35, color: 'var(--muted)' }}>
        Simulation only. The fan is the heat pump&apos;s outdoor fan; the rooms are heated through the floor.
      </div>
    </section>
  );
}

function Row({ name, value, color, testid }: { name: string; value: string; color?: string; testid: string }) {
  return (
    <div style={{ display: 'flex', justifyContent: 'space-between', lineHeight: 1.6 }}>
      <span style={{ color: 'var(--muted)' }}>{name}</span>
      <span data-testid={testid} style={{ color }}>{value}</span>
    </div>
  );
}

const shell: React.CSSProperties = {
  position: 'fixed',
  top: 'calc(var(--header) + 44px)',
  right: 12,
  zIndex: 20,
  width: 236,
  background: 'var(--float-bg)',
  border: '1px solid var(--line)',
  borderRadius: 10,
  padding: '9px 12px',
  fontSize: 11.5,
  color: 'var(--text)',
};
