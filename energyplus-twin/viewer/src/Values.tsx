import { Diamond } from './Building';
import { degrees, type Model, power, type Unit } from './data';
import { flowText, pick, runs, type Values } from './Schematic';
import { type Drawing, type Row, rowsOf } from './layout';

const FAR_C = 1.1; // about 2 °F: more than this between sensor and EnergyPlus is worth a look
function valueOf(r: Row, v: Values, who: 'real' | 'sim'): number | null {
  if (who === 'real' && r.valve) { const open = pick(v.real, r.valve); return open === null ? null : open / 100; }
  if (r.kind !== 'state') return pick(v[who], r.names);
  if (who === 'real') return pick(v.real, r.state);
  const on = runs({ power: r.names }, { ...v, real: null });
  return on === null ? null : Number(on);
}
const show = (r: Row, x: number | null, unit: Unit) => (x === null ? '–' : r.kind === 'temp' ? degrees(x, unit, 1) : r.kind === 'state' ? (x > 0 ? 'On' : 'Off') : r.kind === 'percent' ? `${Math.round(x * 100)}%` : r.kind === 'power' ? power(x) : flowText(x, r.kind === 'water', unit));

/** Every value of the drawing in a list that opens: on the edge page the sensor beside EnergyPlus. */
export default function ValueList({ model, drawing, values: v, unit, source }: { model: Model; drawing: Drawing; values: Values; unit: Unit; source: string }) {
  const rows = rowsOf(model, drawing).map((r) => ({ r, real: valueOf(r, v, 'real'), sim: valueOf(r, v, 'sim') })).filter((x) => x.real !== null || x.sim !== null), both = v.real !== null;
  return (
    <details className="fold values"><summary>All values<span>{rows.length}</span></summary>
      <table>
        <thead><tr><th />{both && <th><i />{source}</th>}<th>{both && <Diamond />}EnergyPlus</th>{both && <th>Difference</th>}</tr></thead>
        <tbody>{rows.map(({ r, real, sim }) => {
          const d = r.kind === 'temp' && real !== null && sim !== null ? real - sim : null, text = d === null ? '' : (d * (unit === 'F' ? 1.8 : 1)).toFixed(1).replace(/^-0\.0$/, '0.0');
          return <tr key={r.label}><td>{r.label}</td>{both && <td>{show(r, real, unit)}</td>}<td>{show(r, sim, unit)}</td>{both && <td data-far={d !== null && Math.abs(d) > FAR_C ? '' : undefined}>{d === null ? '' : `${d > 0 && text !== '0.0' ? '+' : ''}${text.replace('-', '\u2212')}°`}</td>}</tr>;
        })}</tbody>
      </table>
    </details>
  );
}
