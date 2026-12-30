import { createElement as h } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { expect, test } from 'vitest';
import { Inputs, type Preview, type Repeat, Repeats } from './RepeatYear';

const engine = { version: '26.1.0', build: 'abc' };
const plan = (more: object = {}): Preview => ({ possible: true, import_id: 'i', preview_sha256: 'f'.repeat(64), model_is_active: true, repeats_before: 0, open: null, steps_per_hour: 6, model: { sha256: 'a'.repeat(64), file: 'made.idf' }, engine: { now: engine, at_the_check: engine, same: true },
  weather: { file: 'site.epw', sha256: 'b'.repeat(64), from: 'the import', station: null, typical_year: true }, calendar: { start: '2026-01-01', end: '2026-12-31', first_day: 'Thursday', note: 'As in the check' }, schedules: { count: 4, sha256: 'c'.repeat(64) },
  target: { fuel: 'electricity', months: Array(12).fill(100), sha256: 'd'.repeat(64), fitted_parameters: 1, checked_at: '2026-01-01T00:00:00Z', came_from: 'the request that checked this import', used_for_fitting: 'not known' },
  stored_score: { nmbe_pct: 1, cvrmse_pct: 2, pass: true, checked_at: '2026-01-01T00:00:00Z' }, cost: { seconds: null, basis: 'not measured yet', note: 'It waits' }, ...more }) as Preview;
const show = (p: Preview) => renderToStaticMarkup(h(Inputs, { plan: p, busy: false, onStart: () => undefined, onClose: () => undefined }));
const row = (more: object): Repeat => ({ repeat_id: 'r', created_at: '2026-01-02T00:00:00Z', state: 'done', error: null, progress: null, answer: null, ...more });
const answer = { score: { nmbe_pct: 1, cvrmse_pct: 2, pass: true }, largest_month_difference_kwh: 0, repeats_the_stored_year: true, runtime_s: 12, computed_at: '', modeled_kwh: Array(12).fill(1), measured_kwh: Array(12).fill(2), stored_modeled_kwh: Array(12).fill(3), sha256: '' };
const list = (rows: Repeat[]) => renderToStaticMarkup(h(Repeats, { rows }));

test('the preview names every input, where the bills came from and what is not known', () => {
  const page = show(plan());
  for (const text of ['made.idf', 'EnergyPlus 26.1.0, as at the check', 'site.epw', 'not the weather of the bills', '2026-01-01 to 2026-12-31', '4 in the model', '6 an hour', '1,200 kWh', 'the request that checked this import', '<b>not known</b>', 'Time not measured yet', 'The stored score stays']) expect(page).toContain(text);
});
test('another build is named, and what can not run has no start', () => {
  expect(show(plan({ engine: { now: { version: '26.1.0', build: 'x' }, at_the_check: engine, same: false } }))).toContain('of another build');
  const page = show({ possible: false, why: 'no measured values are stored', next: 'POST /x' });
  expect(page).toContain('no measured values are stored');
  expect(page).not.toContain('repeat-start');
});
test('a repetition is no holdout, and a difference is not hidden', () => {
  expect(list([row({ answer })])).toContain('no check with bills that a fit did not see');
  expect(list([row({ answer: { ...answer, repeats_the_stored_year: false, largest_month_difference_kwh: 3.4 } })])).toContain('Not the same as the stored check. The largest difference in a month is 3.4 kWh');
  expect(list([row({ state: 'cancelled' })])).toContain('There is no result');
  expect(list([row({ state: 'failed', error: 'EnergyPlus failed' })])).toContain('Failed: EnergyPlus failed');
});
