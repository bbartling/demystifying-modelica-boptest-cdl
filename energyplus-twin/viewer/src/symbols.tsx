/**
 * Flat symbols of the HVAC schematic.
 *
 * The fan wheel, the coil frame and the copper bends are adapted from the symbols of kelva-bms by Justin Scott
 * (https://github.com/jscott3201/kelva-bms), commit 6b964c74da3cd611cde66a46a4959e43a37660fd:
 *   web/part-kit/air/symbols/fan.svg, heating_coil.svg and cooling_coil.svg
 * Copyright (c) 2026 Aionforge Labs Inc. Used under the MIT license (the project is MIT OR Apache-2.0);
 * text in public/licenses/kelva-bms-MIT.txt. Changed here: colours, simplified, animated.
 */
import type { Kind } from './layout';

const INK = '#6f6b63';
const BLADES =
  'M90.42 78.21Q100.17 83.73 95.76 108.61Q99.55 87.12 90.42 81.79ZM86.79 91.76Q90.71 102.25 71.34 118.48Q88.06 104.45 84.5 94.5ZM75.31 99.8Q71.56 110.36 46.3 110.34Q68.12 110.34 71.79 100.42ZM61.34 98.58Q51.68 104.26 32.34 88Q49.05 102.03 58.24 96.79ZM51.42 88.66Q40.37 86.81 36.01 61.93Q39.79 83.42 50.2 85.31ZM50.2 74.69Q42.93 66.18 55.58 44.3Q44.66 63.2 51.42 71.34ZM58.24 63.21Q58.15 52.01 81.9 43.38Q61.39 50.84 61.34 61.42ZM71.79 59.58Q78.91 50.94 102.65 59.6Q82.15 52.13 75.31 60.2ZM84.5 65.5Q95.51 63.47 108.13 85.36Q97.22 66.46 86.79 68.24Z';
const BENDS = [41, 59, 77, 95, 113].map((y) => `M37 ${y}L23 ${y + 8}`).join('');
export const COOL = '#2f7fc1', HEAT = '#e2622b';
const toneOf = (kind: Kind) => (['cool', 'chiller', 'tower'].includes(kind) ? COOL : ['heat', 'backup', 'boiler'].includes(kind) ? HEAT : '#3d3a35');

function Fan({ on }: { on: boolean }) {
  return (
    <g transform="scale(0.92) translate(-70 -80)">
      <circle cx="70" cy="80" r="47" fill="#fffdf8" stroke={on ? '#1f9d63' : '#c4c1b8'} strokeWidth="4" />
      <g className={on ? 'wheel' : undefined}>
        <circle cx="70" cy="80" r="40" fill={on ? '#dfe7ec' : '#eceae4'} />
        <path d={BLADES} fill={on ? '#5f7c90' : '#b9b5ab'} />
        <circle cx="70" cy="80" r="17" fill="#fffdf8" stroke={INK} strokeWidth="1.2" />
        <circle cx="70" cy="80" r="7" fill={INK} />
      </g>
    </g>
  );
}
function Coil({ on, color }: { on: boolean; color: string }) {
  return (
    <g transform="scale(0.82) translate(-30 -80)">
      <rect x="11" y="18" width="38" height="124" rx="5" fill="#fffdf8" stroke={on ? color : '#b9b5ab'} strokeWidth="3" />
      <rect x="18" y="26" width="24" height="108" rx="2" fill={on ? color : '#eceae4'} opacity={on ? 0.35 : 1} />
      <path d={BENDS} fill="none" stroke={on ? color : '#b9b5ab'} strokeWidth="5.5" strokeLinecap="round" />
    </g>
  );
}
function Wire({ on }: { on: boolean }) { // an electric heater
  const zig = Array.from({ length: 9 }, (_, i) => `${i ? 'L' : 'M'}${i % 2 ? 12 : -12} ${-40 + i * 10}`).join('');
  return <><rect x="-20" y="-51" width="40" height="102" rx="5" fill="#fffdf8" stroke={on ? HEAT : '#b9b5ab'} strokeWidth="2.5" /><path d={zig} fill="none" stroke={on ? HEAT : '#b9b5ab'} strokeWidth="4" strokeLinejoin="round" strokeLinecap="round" /></>;
}
function Blades({ share }: { share: number }) { // a damper: flat in the air when it is open
  return <><rect x="-22" y="-26" width="44" height="52" rx="5" fill="#fffdf8" stroke={INK} strokeWidth="2.5" />{[-14, 0, 14].map((y) => <path key={y} d="M-13 0H13" transform={`translate(0 ${y}) rotate(${Math.round((1 - share) * 78)})`} stroke="#3d3a35" strokeWidth="4" strokeLinecap="round" />)}<circle r="0.1" /></>;
}
function Machine({ kind, on }: { kind: Kind; on: boolean }) {
  const color = on ? toneOf(kind) : '#a9a79f';
  return (
    <>
      <rect x="-56" y="-44" width="112" height="88" rx="14" fill="#fffdf8" stroke={color} strokeWidth="3.5" />
      <g fill="none" stroke={color} strokeWidth="4" strokeLinecap="round" strokeLinejoin="round">
        {kind === 'chiller' && [0, 60, 120].map((a) => <path key={a} transform={`rotate(${a})`} d="M0 -26V26M-7 -20L0 -13L7 -20M-7 20L0 13L7 20" />)}
        {kind === 'boiler' && <path fill={color} stroke="none" d="M1 -28C5 -16 19 -11 19 7C19 20 9 27 0 27C-11 27 -19 19 -19 8C-19 0 -15 -5 -11 -9C-9 -3 -7 0 -4 1C-5 -11 -4 -21 1 -28Z" />}
        {kind === 'tower' && <path d="M-20 26L-12 -4H12L20 26ZM-10 -14C-4 -20 4 -8 10 -14M-10 -25C-4 -31 4 -19 10 -25" />}
        {kind === 'other' && <path d="M-22 0H14M4 -11L15 0L4 11" />}
      </g>
    </>
  );
}
function Pump({ on }: { on: boolean }) {
  const color = on ? '#1f9d63' : '#a9a79f';
  return <><circle r="27" fill="#fffdf8" stroke={color} strokeWidth="3.5" /><path className={on ? 'wheel' : undefined} d="M-12 -14L18 0L-12 14Z" fill={color} /></>;
}

/** A part around its own middle. */
export function Symbol({ kind, on, share }: { kind: Kind; on: boolean; share: number | null }) {
  if (kind === 'fan') return <Fan on={on} />;
  if (kind === 'cool' || kind === 'heat') return <Coil on={on} color={toneOf(kind)} />;
  if (kind === 'backup') return <Wire on={on} />;
  if (kind === 'damper') return <Blades share={share ?? (on ? 1 : 0.5)} />;
  if (kind === 'pump') return <Pump on={on} />;
  if (kind === 'mix') return <><rect x="-34" y="-50" width="68" height="100" rx="8" fill="#fffdf8" stroke={INK} strokeWidth="2.5" /><path d="M0 -38V-14M-9 -23L0 -13L9 -23M-24 22H20M10 12L21 22L10 32" fill="none" stroke="#3d3a35" strokeWidth="4" strokeLinecap="round" strokeLinejoin="round" /></>;
  return <Machine kind={kind} on={on} />;
}
