import { expect, test } from 'vitest';
import data from './house.json';
import { score, bestCase } from './experiment';

test('all combinations are annual EnergyPlus outputs', () => {
  expect(data.grid).toHaveLength(27);
  for (const a of data.axes[0]) for (const b of data.axes[1]) for (const c of data.axes[2]) {
    const r = bestCase([a,b,c], [true,true,true]);
    expect(r.inputs).toEqual([a,b,c]);
    expect(r.months).toHaveLength(12);
    expect(r.months.every(x => Number.isFinite(x) && x>0)).toBe(true);
  }
});
test('score uses billed minus predicted, p=1, and respects pinned plug density', () => {
  expect(score([9,9],[10,10]).bias).toBeCloseTo(20);
  expect(score(data.bills).cv).toBe(0);
  expect(bestCase([0.8,12,2],[false,false,true]).inputs[2]).toBe(2);
});
