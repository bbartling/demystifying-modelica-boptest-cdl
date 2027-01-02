import { useMemo, useState } from 'react';
import type { Model, Range, Unit } from './data';
import Schematic, { Totals, type Values } from './Schematic';
import { drawingOf, families, placeOf, undrawn } from './layout';
import ValueList from './Values';

/** The HVAC screen of both pages: one button for each kind of system, a list when there are several of a kind, the schematic, and its values below. */
export default function SystemTab({ model, values, range, unit, onRoom, source, chosen, onChoose }: { model: Model; values: Values; range: Range; unit: Unit; onRoom: (zone: number) => void; source: string; chosen: string | null; onChoose: (id: string) => void }) {
  const list = useMemo(() => families(model), [model]), here = (chosen && placeOf(list, chosen)) || (list[0] && { family: list[0], item: list[0].items[0] });
  const lost = useMemo(() => undrawn(model), [model]);
  const names = lost.slice(0, 4).join(', ') + (lost.length > 4 ? ` and ${lost.length - 4} more` : '');
  const [last, setLast] = useState<Record<string, string>>({}); // the one that was looked at of each kind
  const drawing = useMemo(() => here && drawingOf(model, here.family, here.item), [model, here?.family, here?.item]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!here || !drawing) return <div className="center"><p>{lost.length ? `No drawing for this system: ${names}` : 'This model has no air or water system.'}</p></div>;
  const go = (id: string) => { const to = placeOf(list, id); if (to) { setLast((l) => ({ ...l, [to.family.id]: id })); onChoose(id); } };
  return (
    <div className="system">
      {(list.length > 1 || here.family.items.length > 1) && <div className="kinds">
        {list.length > 1 && list.map((f) => <button key={f.id} aria-pressed={f === here.family} onClick={() => go(last[f.id] ?? f.items[0].id)}>{f.label}</button>)}
        {here.family.items.length > 1 && <select aria-label={`Which ${here.family.label}`} value={here.item.id} onChange={(e) => go(e.target.value)}>{here.family.items.map((i) => <option key={i.id} value={i.id}>{i.name}</option>)}</select>}
      </div>}
      <Totals model={model} values={values} />
      <Schematic key={here.item.id} model={model} drawing={drawing} values={values} range={range} unit={unit} onRoom={onRoom} onGo={(id) => go(id)} />
      {lost.length > 0 && <p className="lost">Not drawn: {names}</p>}
      <ValueList model={model} drawing={drawing} values={values} unit={unit} source={source} />
    </div>
  );
}
