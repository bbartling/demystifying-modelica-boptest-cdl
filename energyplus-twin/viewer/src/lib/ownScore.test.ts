import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import { Box, OwnScore } from '../components/Guideline14';
import type { Score } from './identity';
import { TwinServer } from './twinServer';

const usual = { nmbe_pct: 5, cvrmse_pct: 15 };
const imported = (verified: unknown, more: Partial<Score> = {}) => ({ status: 'changed', label: 'Checked here', applies: true, reason: '', scope: 'scope', text_matches_reference: false, inputs: { text: 'changed', weather: 'same', engine: 'same' }, changed_inputs: [], unknown_inputs: [],
  evidence: { import_id: 'i', verified }, ...more }) as unknown as Score;
const own = (score: Score) => renderToStaticMarkup(createElement(OwnScore, { server: new TwinServer('http://a'), score, limits: usual }));
const verified = { nmbe_pct: 7.25, cvrmse_pct: 9.5, fuel: 'electricity', checked_at: '2026-12-01T00:00:00+00:00', limits: { nmbe_pct: 5, cvrmse_pct: 15 } };

describe('the stored score of a model that was brought in', () => {
  it('is its own, with its own limits', () => {
    const html = own(imported(verified));
    expect(html).toContain('+7.25 %');
    expect(html).toContain('9.50 %');
    expect(own(imported({ ...verified, limits: { nmbe_pct: 10, cvrmse_pct: 30 } }))).toContain('limit ±10 %');
  });
  it('is still that of its own year after its weather changed, and never that of the house', () => {
    const html = own(imported(verified, { applies: false, changed_inputs: ['weather'], inputs: { text: 'changed', weather: 'changed', engine: 'same' } } as Partial<Score>));
    expect(html).toContain('+7.25 %');
  });
  it('is missing when no year was compared, and says so without a number', () => {
    for (const html of [own(imported(null)), own(imported(undefined)), own({ ...imported(null), evidence: undefined } as Score)]) {
      expect(html).toContain('No year of this model has been compared with bills here.');
      expect(html).not.toMatch(/\d %/);
    }
  });
  it('folds the score of the bundled house and names it as an example', () => {
    const folded = renderToStaticMarkup(createElement(Box, { closed: true, children: '1.23 %' })), plain = renderToStaticMarkup(createElement(Box, { closed: false, children: '1.23 %' }));
    expect(folded).toMatch(/^<details class="gl14-example"[^>]*><summary>Example: the stored score of the bundled house\. It says nothing about the active model\.<\/summary>/);
    expect(folded).not.toContain(' open');
    expect(plain).toBe('1.23 %');
  });
});
