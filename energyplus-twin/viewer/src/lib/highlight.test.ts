import { describe, expect, it } from 'vitest';
import { highlightModelica, highlightModelicaPlain } from './highlight';

const SAMPLE = `within LittleHouse;
model Stage06_ModelicaOnly
  HeatingThermostat ctl;
equation
  connect(ctl.heating, plant.uHeat);
end Stage06_ModelicaOnly;`;

describe('highlightModelica', () => {
  it('does not leak markup into visible text', () => {
    const html = highlightModelica(SAMPLE);
    expect(html).not.toContain('"hl-keyword">');
    expect(html).not.toContain('class="hl-keyword"');
    expect(highlightModelicaPlain(html)).toBe(SAMPLE);
  });

  it('still wraps keywords and strings', () => {
    const html = highlightModelica('model M\n  parameter Real x = 1;\n  annotation(foo="bar");\nend M;');
    expect(html).toContain("class='hl-keyword'>model");
    expect(html).toContain("class='hl-string'>\"bar\"");
  });
});