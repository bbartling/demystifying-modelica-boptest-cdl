import type { Graph } from '../../lib/forecast';
import { clock } from '../../lib/forecast';
import { duration, linesOf, missingOf, nameOf, type Neighbour, type Place, type Told } from '../../lib/operator';
import { useUnits } from '../../lib/useUnits';

const digits = (unit: string | null) => (unit === 'kg/s' ? 3 : unit === 'kg/kg' ? 4 : 2);

/** One value with everything that is needed to judge it: unit, source, age and quality, or what would supply it. */
export function Known({ told }: { told: Told }) {
  const { num } = useUnits();
  if (told.source === 'missing') return <span className="op-missing"><b>Missing</b><small>{told.why}</small></span>;
  return (
    <span className="op-value">
      <b>{num(told.value, told.unit, digits(told.unit))}</b>
      <small>{told.source}{told.point ? ` · ${told.point}` : ''}{told.age_s == null ? ' · age not known' : told.age_s ? ` · ${duration(told.age_s)} old` : ' · of this minute'}{told.quality ? ` · ${told.quality}` : ''}</small>
    </span>
  );
}

function Ways({ title, items, none, onGo }: { title: string; items: Neighbour[]; none: string; onGo: (id: string) => void }) {
  return (
    <div className="op-ways"><h4>{title}</h4>
      {items.length ? items.map((n) => <button key={n.id} type="button" data-id={n.id} title={n.via} onClick={() => onGo(n.id)}><b>{n.name}</b><small>{n.category}</small></button>) : <p className="wb-muted">{none}</p>}
    </div>
  );
}

export function PlaceCard({ place, graph, tz, onGo }: { place: Place; graph: Graph; tz: string | null; onGo: (id: string) => void }) {
  const rows = linesOf(place), known = rows.filter((r) => r.simulated.source !== 'missing' || r.measured.source !== 'missing'), missing = missingOf(rows);
  const parts = place.equipment.parts.map((id) => ({ id, name: nameOf(graph, id), category: graph.equipment.find((e) => e.id === id)?.category ?? '', via: 'a part of it' }));
  return (
    <div className="op-place" data-testid="op-place" data-id={place.equipment.id} data-minute={place.minute}>
      <div className="op-flow">
        <Ways title="Air comes from" items={place.upstream} none="The model names nothing before it." onGo={onGo} />
        <Ways title="Air goes to" items={place.downstream} none="The model names nothing after it." onGo={onGo} />
      </div>
      {!!parts.length && <Ways title="Parts" items={parts} none="" onGo={onGo} />}
      <h4>Values at {clock(place.target, tz)}{place.status !== 'issued' && <span className="op-flag">Forecast {place.status}</span>}</h4>
      {known.length ? (
        <table className="op-values"><thead><tr><th>Quantity</th><th>Simulated</th><th>Measured</th></tr></thead>
          <tbody>{known.map((r) => <tr key={r.name}><th>{r.name}</th><td><Known told={r.simulated} /></td><td><Known told={r.measured} /></td></tr>)}</tbody></table>
      ) : <p className="wb-muted">No value of it is known in this minute.</p>}
      {!!place.commands.length && (
        <>
          <h4>Commands</h4>
          {place.commands.map((c) => (
            <div key={c.point} className="op-command"><b>{c.label ?? c.point}</b>{c.rule && c.rule !== 'used' && <span className="op-flag">{c.rule}</span>}
              <dl>{([['Asked for', c.requested], ['In force', c.accepted], ['Given to the model', c.used], ['Held by the model', c.applied], ['Feedback', c.feedback]] as const).map(([n, t]) => <div key={n}><dt>{n}</dt><dd><Known told={t} /></dd></div>)}</dl></div>
          ))}
        </>
      )}
      {!!missing.length && (
        <details className="op-lacking" data-testid="op-lacking"><summary>{missing.reduce((n, m) => n + m.names.length, 0)} values are missing. What would supply them</summary>
          <ul className="wb-findings">{missing.map((m) => <li key={m.needed + m.why}><b>{m.names.join(', ')}</b><span>Needs {m.needed}.</span><small>{m.why}</small></li>)}</ul></details>
      )}
    </div>
  );
}
