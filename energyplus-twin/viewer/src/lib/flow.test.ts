import { describe, expect, it } from 'vitest';
import { arrange, fold, type Link, type Network, type Part, readingOf, step } from './flow';

const part = (id: string, category = 'x', more: Partial<Part> = {}): Part => ({ id, name: id, category, object: 'X', line: 1, bypass: false, connected: true, zones: [], also_in: [], ...more });
const link = (from: string, to: string, more: Partial<Link> = {}): Link => ({ from, to, node: `${from}>${to}`, by: 'node', section: 'supply', points: {}, ...more });
/** fan -> splitter -> three boxes with their zones -> mixer -> back to the fan; one bypass. */
const net = (): Network => ({
  id: 'n', name: 'N', medium: 'air', object: 'AirLoopHVAC', line: 1, outdoors: [], missing: [{ part: 'b2', node: 'q', side: 'in', why: 'nothing' }],
  parts: ['fan', 'split', 'b1', 'b2', 'b3', 'z1', 'z2', 'z3', 'mix'].map((i) => part(i, i[0] === 'z' ? 'zone' : 'x')).concat(part('by', 'pipe', { bypass: true })),
  links: [link('fan', 'split'), ...['1', '2', '3'].flatMap((n) => [link('split', `b${n}`, { points: { temp_c: `t${n}`, flow_kg_s: `f${n}` } }), link(`b${n}`, `z${n}`), link(`z${n}`, 'mix', { section: 'return' })]), link('split', 'by'), link('by', 'mix', { section: 'return' }), link('mix', 'fan', { by: 'loop', section: 'return' })],
  groups: [{ id: 'group:1', after: 'split', before: 'mix', kinds: ['air terminal', 'zone'], objects: [], members: [['b1', 'z1'], ['b2', 'z2'], ['b3', 'z3']] }],
});
const shuffled = (n: Network): Network => ({ ...n, parts: [...n.parts].reverse(), links: [...n.links].reverse() });

describe('folding', () => {
  it('turns equal branches into one box and keeps every link in it', () => {
    const { boxes, wires } = fold(net(), new Set());
    expect(boxes.map((b) => b.id)).toEqual(['by', 'fan', 'group:1', 'mix', 'split']);
    expect(boxes.find((b) => b.group)!.label).toBe('3 × air terminal');
    expect(wires.find((w) => w.from === 'split' && w.to === 'group:1')!.links).toHaveLength(3);
  });
  it('shows the open end of a folded part on its box', () => {
    expect(fold(net(), new Set()).boxes.find((b) => b.group)!.open).toBe(1);
    expect(fold(net(), new Set(['group:1'])).boxes.find((b) => b.id === 'b2')!.open).toBe(1);
  });
  it('never has a wire that the model does not have', () => {
    const own = new Set(net().links.map((l) => `${l.from}>${l.to}`));
    for (const w of fold(net(), new Set(['group:1'])).wires) expect(own.has(`${w.from}>${w.to}`)).toBe(true);
  });
  it('separates the way there from the way back', () => {
    expect(fold(net(), new Set(), 'return').wires.every((w) => w.section === 'return')).toBe(true);
    expect(fold(net(), new Set(), 'supply').boxes.map((b) => b.id)).not.toContain('mix');
  });
});

describe('places', () => {
  it('goes from left to right with the flow, and does not depend on the order of the input', () => {
    const a = fold(net(), new Set(['group:1'])), b = fold(shuffled(net()), new Set(['group:1']));
    const at = arrange(a.boxes, a.wires);
    for (const w of a.wires) if (!w.closes) expect(at.get(w.to)![0]).toBeGreaterThan(at.get(w.from)![0]);
    expect([...arrange(b.boxes, b.wires)].sort()).toEqual([...at].sort());
    expect(new Set([...at.values()].map(String)).size).toBe(at.size);
  });
  it('takes a moved box and forgets one that is gone', () => {
    const a = fold(net(), new Set());
    const at = arrange(a.boxes, a.wires, { fan: [3, 7], gone: [1, 1] });
    expect(at.has('gone')).toBe(false);
    expect(at.get('fan')![1] - at.get('split')![1]).toBeGreaterThan(5);
  });
  it('ends with a circle in the model', () => {
    const n = { ...net(), links: [link('fan', 'split'), link('split', 'fan')], groups: [] };
    const a = fold(n, new Set());
    expect(arrange(a.boxes, a.wires).size).toBe(a.boxes.length);
  });
});

describe('values', () => {
  const wire = () => fold(net(), new Set()).wires.find((w) => w.to === 'group:1')!;
  it('gives a range and a sum, and no sum when one flow is missing', () => {
    expect(readingOf(wire(), { t1: 12, t2: 13, t3: 14, f1: 1, f2: 2, f3: 3 })).toEqual({ temp: { low: 12, high: 14 }, flow: 6, points: 3 });
    expect(readingOf(wire(), { t1: 12, f1: 1, f2: 2, f3: null }).flow).toBeNull();
    expect(readingOf(wire(), null)).toEqual({ temp: null, flow: null, points: 3 });
  });
});

describe('keys', () => {
  it('follow the flow', () => {
    const { boxes, wires } = fold(net(), new Set()), at = arrange(boxes, wires);
    expect(step('fan', 'ArrowRight', wires, at)).toBe('split');
    expect(step('split', 'ArrowLeft', wires, at)).toBe('fan');
    expect(step('group:1', 'ArrowDown', wires, at)).toBe('by');
    expect(step('by', 'ArrowUp', wires, at)).toBe('group:1');
    expect(step('fan', 'ArrowUp', wires, at)).toBeNull();
  });
});
