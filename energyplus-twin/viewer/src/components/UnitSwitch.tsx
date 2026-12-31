import { setUnits, useUnits } from '../lib/useUnits';

export function UnitSwitch() {
  const { mode } = useUnits();
  return (
    <div className="seg" role="group" aria-label="Unit of temperatures">
      {(['C', 'F'] as const).map((m) => <button key={m} type="button" aria-pressed={mode === m} data-testid={`unit-${m}`} onClick={() => setUnits(m)}>°{m}</button>)}
    </div>
  );
}
