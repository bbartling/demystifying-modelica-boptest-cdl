/** Air and water networks of GET /api/model/flow: what is folded, where each part stands, and which value belongs to a link. Nothing here adds a link. */

export type Part = { id: string; name: string; category: string; object: string | null; line: number | null; bypass: boolean; connected: boolean; zones: string[]; also_in: string[] };
export type Section = 'unit' | 'supply' | 'demand' | 'return';
export type Link = { from: string; to: string; node: string; by: 'node' | 'connector' | 'loop'; section: Section; from_node?: string; points: { temp_c?: string; flow_kg_s?: string } };
export type Group = { id: string; after: string; before: string | null; kinds: string[]; objects: string[]; members: string[][] };
export type Gap = { part: string | null; node: string; side: 'in' | 'out'; why: string };
export type Network = { id: string; name: string; medium: string; object: string; line: number; parts: Part[]; links: Link[]; missing: Gap[]; outdoors: Gap[]; groups: Group[] };
export type Places = Record<string, [number, number]>;
export type FlowDoc = { version_id: string; sha256: string; networks: Network[]; alone: { id: string; name: string; category: string; zones: string[]; why: string }[]; places: Record<string, Places>; note: string };

export type Box = { id: string; label: string; sub: string; part: Part | null; group: Group | null; bypass: boolean; open: number };
export type Wire = { from: string; to: string; links: Link[]; section: Section; closes: boolean };
export type Way = 'all' | 'supply' | 'return';

const kindsOf = (g: Group) => g.kinds.filter((k) => k !== 'zone').join(' + ') || 'zone';

/** The parts that are shown: every group that is not opened becomes one box. */
export function fold(net: Network, opened: ReadonlySet<string>, way: Way = 'all'): { boxes: Box[]; wires: Wire[] } {
  const home = new Map<string, string>();
  for (const g of net.groups) if (!opened.has(g.id)) for (const chain of g.members) for (const id of chain) home.set(id, g.id);
  const gaps = new Map<string, number>();
  for (const g of net.missing) if (g.part) { const at = home.get(g.part) ?? g.part; gaps.set(at, (gaps.get(at) ?? 0) + 1); }
  const wires = new Map<string, Wire>();
  for (const l of net.links) {
    if (way === 'return' ? l.section !== 'return' : way === 'supply' && l.section === 'return') continue;
    const from = home.get(l.from) ?? l.from, to = home.get(l.to) ?? l.to;
    if (from === to) continue;
    const key = `${from}\n${to}\n${l.section}`;
    const w = wires.get(key) ?? { from, to, links: [], section: l.section, closes: l.by === 'loop' && l.section === 'return' };
    w.links.push(l);
    wires.set(key, w);
  }
  const touched = new Set([...wires.values()].flatMap((w) => [w.from, w.to]));
  const shown = (id: string) => way === 'all' || touched.has(id);
  const boxes: Box[] = net.parts.filter((p) => !home.has(p.id) && shown(p.id)).map((p) => ({ id: p.id, label: p.name, sub: p.bypass ? 'bypass' : p.category, part: p, group: null, bypass: p.bypass, open: gaps.get(p.id) ?? 0 }));
  for (const g of net.groups) if (!opened.has(g.id) && shown(g.id)) boxes.push({ id: g.id, label: `${g.members.length} × ${kindsOf(g)}`, sub: g.kinds.includes('zone') ? 'each with its zone' : 'side by side', part: null, group: g, bypass: false, open: gaps.get(g.id) ?? 0 });
  return { boxes: boxes.sort((a, b) => (a.id < b.id ? -1 : 1)), wires: [...wires.values()].sort((a, b) => (a.from + a.to < b.from + b.to ? -1 : 1)) };
}

/** Column by the longest way from a beginning, row by the parts before. The way back to the beginning does not count. The same for any order of the input. */
export function arrange(boxes: Box[], wires: Wire[], moved: Places = {}): Map<string, [number, number]> {
  const ids = boxes.map((b) => b.id).sort();
  const forward = wires.filter((w) => !w.closes);
  const before = new Map<string, string[]>(ids.map((i) => [i, []]));
  for (const w of forward) before.get(w.to)?.push(w.from);
  const column = new Map<string, number>();
  const visit = (id: string, path: Set<string>): number => {
    const known = column.get(id);
    if (known !== undefined) return known;
    if (path.has(id)) return 0; // a circle in the model: it is drawn and does not hang the page
    path.add(id);
    const c = Math.max(-1, ...before.get(id)!.map((b) => visit(b, path))) + 1;
    path.delete(id);
    column.set(id, c);
    return c;
  };
  ids.forEach((i) => visit(i, new Set()));
  const bypass = new Set(boxes.filter((b) => b.bypass).map((b) => b.id));
  const out = new Map<string, [number, number]>();
  for (let c = 0; c <= Math.max(0, ...column.values()); c++) {
    const here = ids.filter((i) => column.get(i) === c);
    const want = (i: string) => { const rows = before.get(i)!.map((b) => out.get(b)?.[1]).filter((r): r is number => r !== undefined); return rows.length ? rows.reduce((a, b) => a + b, 0) / rows.length : 0; };
    here.sort((a, b) => Number(bypass.has(a)) - Number(bypass.has(b)) || want(a) - want(b) || (a < b ? -1 : 1));
    const middle = here.length ? here.reduce((s, i) => s + want(i), 0) / here.length : 0;
    here.forEach((i, n) => out.set(i, [c, middle + n - (here.length - 1) / 2]));
  }
  for (const [id, at] of Object.entries(moved)) if (out.has(id)) out.set(id, at);
  const top = Math.min(0, ...[...out.values()].map(([, r]) => r)), left = Math.min(0, ...[...out.values()].map(([c]) => c));
  for (const [id, [c, r]] of out) out.set(id, [c - left, r - top]);
  return out;
}

export type Reading = { temp: { low: number; high: number } | null; flow: number | null; points: number };
/** What a run says about a wire. Several links give the range of temperatures and the sum of the flows, and a sum only when no flow is missing. */
export function readingOf(w: Wire, sample: Record<string, number | null> | null): Reading {
  const get = (name?: string) => (name && sample ? sample[name] ?? null : null);
  const temps = w.links.map((l) => get(l.points.temp_c)).filter((v): v is number => v !== null);
  const flows = w.links.map((l) => get(l.points.flow_kg_s));
  return { temp: temps.length ? { low: Math.min(...temps), high: Math.max(...temps) } : null, flow: flows.length && !flows.includes(null) ? (flows as number[]).reduce((a, b) => a + b, 0) : null, points: w.links.filter((l) => l.points.temp_c).length };
}

/** The part to go to with an arrow key: along the flow, against it, or up and down in the column. */
export function step(at: string, key: string, wires: Wire[], places: Map<string, [number, number]>): string | null {
  const here = places.get(at);
  if (!here) return null;
  const near = (ids: string[]) => ids.filter((i) => places.has(i)).sort((a, b) => Math.abs(places.get(a)![1] - here[1]) - Math.abs(places.get(b)![1] - here[1]) || (a < b ? -1 : 1))[0] ?? null;
  if (key === 'ArrowRight') return near(wires.filter((w) => w.from === at).map((w) => w.to));
  if (key === 'ArrowLeft') return near(wires.filter((w) => w.to === at).map((w) => w.from));
  const column = [...places].filter(([, p]) => Math.abs(p[0] - here[0]) < 0.5);
  if (key === 'ArrowDown') return near(column.filter(([, p]) => p[1] > here[1]).map(([i]) => i));
  if (key === 'ArrowUp') return near(column.filter(([, p]) => p[1] < here[1]).map(([i]) => i));
  return null;
}
