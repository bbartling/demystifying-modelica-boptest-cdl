import { degrees, power, type Unit } from './data';
import { Diamond } from './Building';
import { LIMIT_C } from './link';
import type { Row } from './plant';
import { flowText } from './System';

const show = (r: Row, v: number | null, unit: Unit) => (v === null ? '–' : r.kind === 'temp' ? degrees(v, unit, 1) : r.kind === 'state' ? (v > 0 ? 'On' : 'Off') : r.kind === 'percent' ? `${Math.round(v)}%` : r.kind === 'power' ? power(v) : flowText(v, r.kind === 'water', unit));
/** What the building and EnergyPlus say about the same thing. Null: there is nothing to compare. */
export function apart(r: Row, unit: Unit): { text: string; far: boolean } | null {
  if (r.real === null || r.model === null || r.unlike) return null;
  const d = r.real - r.model, sign = (v: string) => (/^-?0(\.0)?$/.test(v) ? v.replace('-', '') : v.startsWith('-') ? v.replace('-', '\u2212') : `+${v}`);
  if (r.kind === 'temp') return { text: `${sign((d * (unit === 'F' ? 1.8 : 1)).toFixed(1))}°`, far: Math.abs(d) > LIMIT_C };
  if (r.kind === 'percent') return { text: `${sign(d.toFixed(0))}%`, far: Math.abs(d) > 20 };
  return r.kind === 'state' ? { text: d ? 'differs' : 'same', far: d !== 0 } : null;
}

/** Every value of the drawing: what is read from and written to the building, beside what EnergyPlus says. */
export default function Points({ rows, live, held, from, unit, halves }: { rows: Row[]; live: boolean; held?: boolean; from: string; unit: Unit; halves: boolean }) {
  if (!rows.length) return null;
  const cut = halves ? Math.ceil(rows.length / 2) : rows.length;
  return (
    <section className="card points" aria-label="Values of this drawing">
      {[rows.slice(0, cut), rows.slice(cut)].filter((x) => x.length).map((some, i) => <table key={i}>
        <thead><tr><th />{live && <th><i />{from}</th>}<th><Diamond />EnergyPlus</th>{live && <th>Diff</th>}</tr></thead>
        <tbody>{some.map((r) => {
          const d = live && !held ? apart(r, unit) : null;
          return <tr key={r.label} data-far={d?.far || undefined}><td>{r.label}{live && r.way !== 'read' && <em>{r.way}{r.at ? `, ${new Date(r.at).toLocaleTimeString('en-US', { hour: 'numeric', minute: '2-digit' })}` : ''}</em>}</td>{live && <td>{show(r, r.real, unit)}</td>}<td>{show(r, r.model, unit)}</td>{live && <td><span>{d?.text}</span></td>}</tr>;
        })}</tbody>
      </table>)}
    </section>
  );
}
