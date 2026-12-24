import type { Check } from '../lib/controllers';
import type { Sample } from '../lib/twinServer';
import { formatTemp, type UnitMode } from '../lib/units';
import { UnitDrawing } from './UnitWidget';

const FULL_W = 3500;
const strength = (w: number) => (w > 1 ? Math.min(1, 0.3 + w / FULL_W) : 0);

type Props = { sample: Sample | null; unit: UnitMode; fan: 'auto' | 'on'; onFan: (f: 'auto' | 'on') => void; check: Check | null; published: boolean | null };

/** The heat pump of the model: every number is an EnergyPlus result. */
export function TwinUnit({ sample, unit, fan, onFan, check, published }: Props) {
  const v = (name: string) => sample?.[name] ?? 0;
  const kw = (w: number) => (w > 1 ? `${(w / 1000).toFixed(2)} kW` : 'off');
  const turning = v('fan_power_w') > 1;
  return (
    <section className="card sim" data-testid="unit">
      <h2>Heat pump</h2>
      <UnitDrawing turning={turning} heat={strength(v('heating_power_w'))} cool={strength(v('cooling_power_w'))} />
      <dl>
        <dt>Fan</dt><dd data-testid="fan-value">{turning ? `${Math.round(v('fan_power_w'))} W` : 'off'}</dd>
        <dt>Compressor</dt><dd data-testid="heat-value">{kw(v('compressor_heating_w'))}</dd>
        <dt>Backup heat</dt><dd data-testid="backup-value">{kw(v('backup_heating_w'))}</dd>
        <dt>Cooling</dt><dd data-testid="cool-value">{kw(v('cooling_power_w'))}</dd>
        <dt>Supply air</dt><dd>{formatTemp(sample?.supply_air_temp_c ?? null, unit)}</dd>
      </dl>
      <div className="seg" role="group" aria-label="Fan">
        {(['auto', 'on'] as const).map((f) => <button key={f} type="button" data-testid={`fan-${f}`} aria-pressed={fan === f} onClick={() => onFan(f)}>Fan {f}</button>)}
      </div>
      {check && check.state !== 'waiting' && <div className={check.state === 'pass' ? 'good' : 'bad'} data-testid="unit-check" title={check.text}>{check.state === 'pass' ? '✓ Unit follows the call' : `✕ ${check.text}`}</div>}
      {published !== null && <div className={published ? 'good' : 'note'} data-testid="published">{published ? '✓ Points stored in Normal Framework' : 'Points not stored yet'}</div>}
    </section>
  );
}
