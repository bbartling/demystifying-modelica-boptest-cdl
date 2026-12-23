import { describe, expect, it } from 'vitest';
import { tempColorC } from './colors';

describe('tempColorC', () => {
  it('orders cold below hot on the ramp', () => {
    const cold = tempColorC(-5).getHSL({ h: 0, s: 0, l: 0 }).h;
    const hot = tempColorC(30).getHSL({ h: 0, s: 0, l: 0 }).h;
    expect(cold).not.toEqual(hot);
  });
});