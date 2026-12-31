import { useMemo, useSyncExternalStore } from 'react';
import { changeText, spreadText, type UnitMode, valueText } from './units';

/** One choice of °C or °F for every page of the viewer. It is kept in this browser. */
const KEY = 'twin_units';
const listeners = new Set<() => void>();
let mode: UnitMode = 'C';
try { if (localStorage.getItem(KEY) === 'F') mode = 'F'; } catch { /* no storage: °C */ }

export function setUnits(next: UnitMode) {
  mode = next;
  try { localStorage.setItem(KEY, next); } catch { /* the choice lasts until the page is closed */ }
  listeners.forEach((f) => f());
}
const subscribe = (f: () => void) => { listeners.add(f); return () => { listeners.delete(f); }; };

type Unit = string | null | undefined;
type Value = number | null | undefined;
export function useUnits() {
  const now = useSyncExternalStore(subscribe, () => mode, () => mode);
  return useMemo(() => ({
    mode: now,
    num: (v: Value, unit?: Unit, digits?: number) => valueText(v, unit, now, digits),
    spread: (v: Value, unit?: Unit, digits?: number) => spreadText(v, unit, now, digits),
    delta: (v: Value, unit?: Unit) => changeText(v, unit, now),
  }), [now]);
}
