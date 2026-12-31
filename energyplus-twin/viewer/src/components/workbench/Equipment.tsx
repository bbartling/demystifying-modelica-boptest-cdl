import { useState } from 'react';
import type { TwinServer } from '../../lib/twinServer';
import { Problem, useDoc } from './parts';
import { show } from '../../lib/physics';

type Point = { name: string; direction: 'input' | 'output'; unit: string | null; writable: boolean; object: string; label: string; low?: number | null; high?: number | null; variable?: string; actuator?: string[]; key?: string };
type Item = { id: string; category: string; type: string; name: string; parent?: string | null; serves?: string[] }; // the server leaves out what is empty, for example what a pump serves
type Graph = { building: string; zones: { id: string; name: string; floor_area_m2: number | null; surfaces: string[]; equipment: string[] }[]; equipment: Item[]; connections: { from: string; to: string; node: string }[]; points: Point[]; notes: string[]; run_profile: string };

/** The building as its text describes it: nothing here is written for one house. */
export function Equipment({ server }: { server: TwinServer }) {
  const { doc, error, reload } = useDoc<Graph>(server, '/api/model/graph');
  const [open, setOpen] = useState<string | null>(null);
  if (error) return <Problem failure={new Error(error)} onRetry={reload} />;
  if (!doc) return <p role="status">Reading the model…</p>;
  const zones = doc.zones.map((z) => z.id);
  const of = (id: string) => doc.points.filter((p) => p.object === id).length;
  const name = (id: string) => doc.equipment.find((e) => e.id === id)?.name ?? doc.zones.find((z) => z.id === id)?.name ?? id;
  const known = new Set(doc.equipment.map((e) => e.id));
  const tops = doc.equipment.filter((e) => !e.parent || !known.has(e.parent));
  const shared = tops.filter((e) => e.serves?.length !== 1);
  const points = doc.points.filter((p) => !open || p.object === open);
  const button = (id: string, text: string, sub: string) => <button type="button" className="wb-node" aria-pressed={open === id} onClick={() => setOpen(open === id ? null : id)}><b>{text}</b><small>{sub}{of(id) ? ` · ${of(id)} points` : ''}</small></button>;
  const branch = (e: Item) => {
    const parts = doc.equipment.filter((x) => x.parent === e.id);
    return <li key={e.id}>{button(e.id, e.name, e.category)}{parts.length > 0 && <ul>{parts.map(branch)}</ul>}</li>;
  };
  return (
    <div className="wb" data-testid="equipment">
      <section className="models-card">
        <h2>{doc.building}: {doc.zones.length} {doc.zones.length === 1 ? 'zone' : 'zones'}, {doc.equipment.length} parts, {doc.points.length} points</h2>
        {doc.notes.map((n) => <p key={n} className="wb-warn">{n}</p>)}
        <div className="wb-plant">
          {shared.length > 0 && <div><h3>Shared</h3><ul className="wb-tree">{shared.map(branch)}</ul></div>}
          <div className="wb-zones">
            {doc.zones.map((z) => (
              <div key={z.id} className="wb-zone">{button(z.id, z.name, `zone${z.floor_area_m2 ? ` · ${z.floor_area_m2} m²` : ''}`)}<ul className="wb-tree">{tops.filter((e) => e.serves?.length === 1 && e.serves[0] === z.id).map(branch)}</ul></div>
            ))}
          </div>
        </div>
        <details><summary>{doc.connections.length} connections through shared nodes</summary><ul className="wb-plain">{doc.connections.map((c, i) => <li key={i}>{name(c.from)} → {name(c.to)} <code>{c.node}</code></li>)}</ul></details>
      </section>
      <section className="models-card">
        <h2>Points{open ? ` of ${zones.includes(open) ? 'zone ' : ''}${name(open)}` : ''} {open && <button type="button" className="wb-link" onClick={() => setOpen(null)}>show all</button>}</h2>
        <div className="wb-scroll"><table><thead><tr><th>Point</th><th>What</th><th>Unit</th><th>Access</th><th>In EnergyPlus</th></tr></thead>
          <tbody>{points.map((p) => <tr key={p.name}><th><code>{p.name}</code></th><td>{p.label}</td><td>{p.unit ?? '–'}</td><td>{p.writable ? `write${p.low != null && p.high != null ? `, ${p.low} to ${p.high}` : ''}` : 'read'}</td><td>{show(p.variable ?? p.actuator)}</td></tr>)}</tbody></table></div>
      </section>
    </div>
  );
}
