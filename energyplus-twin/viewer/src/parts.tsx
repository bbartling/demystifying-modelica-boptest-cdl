import type { ReactNode } from 'react';
import { Diamond } from './Building';
import { degrees, type Model, type Range, tint, type Unit } from './data';

export const kept = (key: string, other: string) => localStorage.getItem(`twin-${key}`) ?? other;
export const keep = (key: string, value: string) => localStorage.setItem(`twin-${key}`, value);

export function Top<T extends string>({ children, tabs, tab, onTab, unit, onUnit }: { children: ReactNode; tabs: readonly (readonly [T, string])[]; tab: T; onTab: (t: T) => void; unit: Unit; onUnit: () => void }) {
  return (
    <header className="top">
      <div className="which">{children}</div>
      <nav>{tabs.map(([id, name]) => <button key={id} aria-pressed={tab === id} onClick={() => onTab(id)}>{name}</button>)}</nav>
      <button className="unit" onClick={onUnit} aria-label="Change between Fahrenheit and Celsius">°{unit}</button>
    </header>
  );
}

/** Floors, roof and wall temperatures, on the right of the building. */
export function Tools({ model, level, onLevel, roof, onRoof, plan, onPlan, physics, onPhysics }: { model: Model; level: number | null; onLevel: (l: number) => void; roof: boolean; onRoof: () => void; plan: boolean; onPlan: () => void; physics: boolean | null; onPhysics: () => void }) {
  const floors = [...new Set(model.zones.map((z) => z.floor))].sort((a, b) => b - a);
  return (
    <aside>
      {floors.length > 1 && floors.map((f, i) => <button key={f} aria-pressed={level === f} aria-label={`Floor ${floors.length - i}`} onClick={() => onLevel(f)}>{floors.length - i}</button>)}
      {physics !== null && <button aria-pressed={physics} aria-label="Wall temperatures" title="Wall temperatures" onClick={onPhysics}><Diamond /></button>}
      <button aria-pressed={plan} aria-label="Floor plan" title="Floor plan" onClick={onPlan}><svg viewBox="0 0 24 24"><path d="M4 4h16v16H4zM4 11h7M11 4v10M11 18v2M15 20v-7h5" /></svg></button>
      <button aria-pressed={roof} aria-label="Roof" title="Roof" onClick={onRoof}><svg viewBox="0 0 24 24"><path d="M3 12L12 5l9 7M6 11v8h12v-8" /></svg></button>
    </aside>
  );
}

export const topFloor = (model: Model) => { const f = [...new Set(model.zones.map((z) => z.floor))]; return f.length > 1 ? Math.max(...f) : null; };
export const Scale = ({ range, unit }: { range: Range; unit: Unit }) => <div className="scale"><span>{degrees(range.low, unit)}</span><i style={{ background: `linear-gradient(90deg, ${[0, 0.25, 0.5, 0.75, 1].map((x) => tint(range.low + x * (range.high - range.low), range)).join(',')})` }} /><span>{degrees(range.high, unit)}</span></div>;
export const Wait = () => <div className="center"><div className="dots" /></div>;
