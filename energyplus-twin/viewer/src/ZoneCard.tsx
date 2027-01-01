import { useEffect, useState } from 'react';
import { json } from './api';
import { plain } from './data';
import { feet2, Fold, List, type Setting, spaced, type Wall, Walls } from './facts';

interface Around { what: string; to: string; zone: boolean; construction: string | null; area_m2: number; glass_m2: number }
interface Zone { name: string; floor_area_m2: number | null; volume_m3: number | null; multiplier: number; window_share: number | null; energy: Setting[]; around: Around[]; walls: Wall[]; equipment: { name: string; category: string; object: string }[]; idf: string }

/** How one room is set up in the model: a right-click on the room opens it. To be read, like the Model tab. */
export default function ZoneCard({ id, onClose }: { id: string; onClose: () => void }) {
  const [z, setZ] = useState<Zone | null>(null), [error, setError] = useState('');
  useEffect(() => { let alive = true; setError(''); json<Zone>(`/api/pages/zone/${encodeURIComponent(id)}`).then((d) => alive && setZ(d), (e) => alive && setError(e.message)); return () => { alive = false; }; }, [id]);
  useEffect(() => { const key = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose(); }; addEventListener('keydown', key); return () => removeEventListener('keydown', key); }, [onClose]);
  const size: Setting[] = z ? [
    ...(z.floor_area_m2 ? [{ name: 'Floor', value: feet2(z.floor_area_m2) }] : []), ...(z.floor_area_m2 && z.volume_m3 ? [{ name: 'Ceiling height', value: `${((z.volume_m3 / z.floor_area_m2) * 3.281).toFixed(1)} ft` }] : []),
    ...(z.window_share !== null ? [{ name: 'Windows in outside walls', value: `${Math.round(z.window_share * 100)}%` }] : []), ...(z.multiplier > 1 ? [{ name: 'Counts as', value: `${z.multiplier} rooms` }] : []),
  ] : [];
  const r = (name: string | null) => z?.walls.find((w) => w.name.toLowerCase() === (name ?? '').toLowerCase())?.r_ip;
  return (
    <section className="card" role="dialog" aria-label="Room details">
      <header><h2>{z ? plain(z.name) : 'Room'}</h2><button onClick={onClose} aria-label="Close" autoFocus><svg viewBox="0 0 24 24"><path d="M6 6l12 12M18 6L6 18" /></svg></button></header>
      {error ? <p>{error}</p> : !z ? <div className="dots" /> : (
        <div>
          <List rows={[...size, ...z.energy]} />
          <h3>Around this room</h3>
          <table><thead><tr><th>Side</th><th>Area</th><th>Windows</th><th>R-value</th></tr></thead>
            <tbody>{z.around.map((a, i) => <tr key={i}><td>{a.what}<small>to {a.zone ? plain(a.to) : a.to}</small></td><td>{feet2(a.area_m2)}</td><td>{a.glass_m2 ? feet2(a.glass_m2) : '–'}</td><td>{r(a.construction) ?? '–'}</td></tr>)}</tbody></table>
          <Fold name="Wall types" says={`${z.walls.length}`}>{() => <Walls walls={z.walls} />}</Fold>
          {z.equipment.length > 0 && <Fold name="HVAC of this room" says={`${z.equipment.length}`}>{() => <ul>{z.equipment.map((e) => <li key={e.name}>{plain(e.name)}<small>{spaced(e.object)}</small></li>)}</ul>}</Fold>}
          <Fold name="IDF objects">{() => <pre tabIndex={0}>{z.idf}</pre>}</Fold>
        </div>
      )}
    </section>
  );
}
