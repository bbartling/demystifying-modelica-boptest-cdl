import type { ComponentType } from 'react';
import { deltaOf, isOn, type SchematicNode, simOf, type Values } from '../../lib/schematic';
import { signed } from '../../lib/twinView';
import { formatSi, quantityOf } from '../../lib/units';
import { Coil, FanWheel } from '../UnitWidget';

type Props = { node: SchematicNode; values: Values };

const strength = (n: SchematicNode, v: Values) => (isOn(v, n.bind?.active ?? n.bind?.sim) ? Math.min(1, 0.3 + (simOf(v, n.bind?.sim) ?? 0) / (n.full ?? 3500)) : 0);
const simText = (n: SchematicNode, v: Values) => formatSi(simOf(v, n.bind?.sim), quantityOf(n.unit), v.mode);
const realOf = (n: SchematicNode, v: Values) => (n.bind?.real ? v.real[n.bind.real] : undefined);

/** Name and simulator value under a piece of equipment. */
function Caption({ node: n, values: v }: Props) {
  return (
    <g textAnchor="middle">
      <text x={n.x + n.w / 2} y={n.y + n.h + 17} className="name">{n.label}</text>
      {n.bind?.sim && <text x={n.x + n.w / 2} y={n.y + n.h + 34} className="sim small" data-testid={`value-${n.id}`}>{simText(n, v)}</text>}
    </g>
  );
}

/** Puts a symbol drawn in its own coordinates into the box of the node. */
const fit = (n: SchematicNode, x: number, y: number, w: number, h: number) => {
  const k = Math.min(n.w / w, n.h / h);
  return `translate(${n.x + (n.w - w * k) / 2 - x * k} ${n.y + (n.h - h * k) / 2 - y * k}) scale(${k})`;
};

function Fan(p: Props) {
  return <><g transform={fit(p.node, 21, 31, 98, 98)}><FanWheel turning={isOn(p.values, p.node.bind?.active ?? p.node.bind?.sim)} /></g><Caption {...p} /></>;
}

const coil = (color: string, sign: string) => function CoilNode(p: Props) {
  const on = strength(p.node, p.values);
  return <><g transform={fit(p.node, 8, 0, 44, 144)} data-on={on > 0}><Coil x={0} color={color} strength={on} sign={sign} /></g><Caption {...p} /></>;
};

function ElectricHeat(p: Props) {
  const { x, y, w, h } = p.node;
  const on = strength(p.node, p.values);
  const wire = Array.from({ length: 9 }, (_, i) => `${i ? 'L' : 'M'}${x + (i % 2 ? w - 12 : 12)} ${y + 14 + (i * (h - 28)) / 8}`).join('');
  return (
    <>
      <rect x={x} y={y} width={w} height={h} rx="4" className="part" />
      {on > 0 && <path d={wire} className="wire" stroke="#ff6a2b" strokeWidth="12" opacity={0.6 * on} filter="url(#unit-glow)" />}
      <path d={wire} className="wire" data-on={on > 0} stroke={on > 0 ? '#ffb27a' : '#7b8a99'} strokeWidth="3" />
      <Caption {...p} />
    </>
  );
}

function AirHandler({ node: n, values: v }: Props) {
  const status = n.bind?.status ? v.status[n.bind.status] : undefined;
  return (
    <>
      <rect x={n.x} y={n.y} width={n.w} height={n.h} rx="10" className="cabinet" />
      <text x={n.x + 16} y={n.y + 25} className="title">{n.label}</text>
      {status && <text x={n.x + n.w - 16} y={n.y + 25} textAnchor="end" className="title mode" data-testid="schematic-mode">{status}</text>}
    </>
  );
}

function Zone({ node: n, values: v }: Props) {
  const status = n.bind?.status ? v.status[n.bind.status] : undefined;
  const cx = n.x + n.w / 2;
  return (
    <>
      <path d={`M${n.x} ${n.y + n.h}V${n.y}L${cx} ${n.y - 34}L${n.x + n.w} ${n.y}V${n.y + n.h}Z`} className="cabinet" strokeLinejoin="round" />
      <text x={cx} y={n.y + 14} textAnchor="middle" className="name">{n.label}</text>
      <text x={cx} y={n.y + 46} textAnchor="middle" className="sim big" data-testid={`value-${n.id}`}>{simText(n, v)}</text>
      {status && <text x={cx} y={n.y + 70} textAnchor="middle" className="name">{status}</text>}
    </>
  );
}

/** Reading on a leader line. Blue is the simulator, amber the device, with their difference under them. */
function Sensor({ node: n, values: v }: Props) {
  const real = realOf(n, v);
  const both = n.bind?.sim !== undefined && real !== undefined;
  const quantity = n.unit ? quantityOf(n.unit) : (real?.quantity ?? 'none');
  const delta = deltaOf(n, v);
  const scale = quantity === 'temperature' ? (v.mode === 'F' ? 1.8 : 1) : 1;
  const [px, py] = n.at ?? [n.x + n.w / 2, n.y + n.h];
  const middle = [n.x + n.w / 2, n.y + n.h / 2];
  const h = both ? n.h : Math.min(n.h, 76);
  return (
    <g className={n.bind?.sim ? 'sim' : 'real'}>
      {n.at && <><path d={`M${middle[0]} ${middle[1]}L${px} ${py}`} className="leader" /><circle cx={px} cy={py} r="7" className="probe" /></>}
      <rect x={n.x} y={n.y} width={n.w} height={h} rx="10" className="plate" />
      <text x={n.x + 14} y={n.y + 21} className="name">{n.label}</text>
      {n.bind?.sim && (
        <>
          <text x={n.x + 14} y={n.y + 40} className="sim tiny">EnergyPlus</text>
          <text x={n.x + 14} y={n.y + 66} className="sim big" data-testid={`sim-${n.id}`}>{formatSi(simOf(v, n.bind.sim), quantity, v.mode)}</text>
        </>
      )}
      {real && (
        <g textAnchor={both ? 'end' : 'start'}>
          <text x={both ? n.x + n.w - 14 : n.x + 14} y={n.y + 40} className="real tiny">{both ? 'Real · ' : 'Real BACnet · '}{real.name}</text>
          <text x={both ? n.x + n.w - 14 : n.x + 14} y={n.y + 64} className={`real ${both ? 'big' : 'mid'}`} data-testid={`real-${n.id}`}>{formatSi(real.value, real.quantity === 'none' ? quantity : real.quantity, v.mode)}</text>
          {real.error && <title>{`${real.name}: ${real.error}`}</title>}
        </g>
      )}
      {both && (
        <text x={n.x + 14} y={n.y + 94} className={n.primary ? 'name primary' : 'name'} data-testid={`delta-${n.id}`}>
          Δ = <tspan className="real">Real</tspan> − <tspan className="sim">Sim</tspan> = <tspan className="strong">{signed(delta === null ? null : delta * scale)}{delta === null ? '' : ` °${v.mode}`}</tspan>
        </text>
      )}
    </g>
  );
}

function Relay({ node: n, values: v }: Props) {
  const real = realOf(n, v);
  const on = real?.value === null || real?.value === undefined ? null : real.value > 0;
  const middle = n.y + n.h / 2;
  return (
    <g data-testid={`node-relay-${n.id}`} data-on={on === true}>
      <rect x={n.x} y={n.y} width={n.w} height={n.h} rx="4" className="plate real" />
      <circle cx={n.x + 15} cy={middle} r="6" fill={on ? 'var(--real)' : '#2a3544'} />
      <text x={n.x + 29} y={middle + 4} className="real small">{real?.name ?? n.label}</text>
      <text x={n.x + n.w - 10} y={middle + 4} textAnchor="end" className="real small strong">{on === null ? '—' : on ? 'ON' : 'OFF'}</text>
      <title>{n.label}</title>
    </g>
  );
}

function Outdoor({ node: n, values: v }: Props) {
  return (
    <g className="sim">
      <rect x={n.x} y={n.y} width={n.w} height={n.h} rx={n.h / 2} className="plate" />
      <text x={n.x + n.w / 2} y={n.y + n.h / 2 + 6} textAnchor="middle"><tspan className="name">{n.label} </tspan><tspan className="sim strong" data-testid={`value-${n.id}`}>{simText(n, v)}</tspan></text>
    </g>
  );
}

/** Any type without a drawing yet: a labelled box that still shows its values. */
function Plain({ node: n, values: v }: Props) {
  const real = realOf(n, v);
  const cx = n.x + n.w / 2;
  return (
    <g textAnchor="middle" data-testid={`plain-${n.id}`}>
      <rect x={n.x} y={n.y} width={n.w} height={n.h} rx="8" className="cabinet" strokeDasharray="6 4" />
      <text x={cx} y={n.y + 20} className="name">{n.label}</text>
      <text x={cx} y={n.y + 35} className="tiny">{n.type.replaceAll('_', ' ')}</text>
      {n.bind?.sim && <text x={cx} y={n.y + 54} className="sim small">{simText(n, v)}</text>}
      {real && <text x={cx} y={n.y + 71} className="real small">{formatSi(real.value, real.quantity, v.mode)}</text>}
    </g>
  );
}

/** Drawings by node type. A new type works at once as a plain box; add its drawing here when it earns one. */
export const DRAWINGS: Record<string, ComponentType<Props>> = {
  air_handler: AirHandler,
  fan: Fan,
  heating_coil: coil('#ff6a2b', 'M26 9.5H34M30 5.5V13.5'),
  cooling_coil: coil('#3b9be8', 'M26 9.5H34'),
  electric_heat: ElectricHeat,
  zone: Zone,
  outdoor: Outdoor,
  duct_sensor: Sensor,
  relay: Relay,
};
export const drawingOf = (type: string) => DRAWINGS[type] ?? Plain;
