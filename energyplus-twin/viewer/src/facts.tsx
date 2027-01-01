import { useState } from 'react';

/** Small parts that the Model tab and the window of a room share. */
export interface Setting { name: string; value: string; why?: string }
export interface Wall { name: string; kinds: string[]; area_m2: number; r_ip: number | null; layers: { name: string; mm: number | null }[] }
export const spaced = (v: unknown) => String(v).replace(/([a-z])([A-Z])/g, '$1 $2');
export const feet2 = (m2: number) => `${Math.round(m2 * 10.764).toLocaleString('en-US')} ft²`;

export const List = ({ rows }: { rows: Setting[] }) => <dl className="facts">{rows.map((r) => <div key={r.name + r.value}><dt>{r.name}</dt><dd>{spaced(r.value)}</dd>{r.why && <p>{r.why}</p>}</div>)}</dl>;
/** A part of the page that opens. Its content is made when it is opened first. */
export function Fold({ name, says, open = false, children }: { name: string; says?: string; open?: boolean; children: () => React.ReactNode }) {
  const [seen, setSeen] = useState(open);
  return <details className="fold" open={open} onToggle={(e) => { if (e.currentTarget.open) setSeen(true); }}><summary>{name}{says && <span>{says}</span>}</summary>{seen && children()}</details>;
}
export function Walls({ walls }: { walls: Wall[] }) {
  return <div className="walls">{walls.map((w) => (
    <section key={w.name}>
      <h3>{spaced(w.name)}{w.r_ip !== null && <b>R-{w.r_ip}</b>}</h3><p className="soft">{w.kinds.join(', ')}, {feet2(w.area_m2)}</p>
      <ol>{w.layers.map((l, i) => <li key={i} style={{ flexGrow: Math.max(40, Math.min(160, l.mm ?? 40)) }}><span>{spaced(l.name)}</span>{l.mm ? <em>{(l.mm / 25.4).toFixed(1)} in</em> : null}</li>)}</ol>
      <p className="ends"><span>Outside</span><span>Inside</span></p>
    </section>
  ))}</div>;
}
