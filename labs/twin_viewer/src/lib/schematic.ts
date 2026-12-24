import type { Sample } from './twinServer';
import type { Quantity, UnitMode } from './units';

/**
 * A system drawing as data: equipment and sensors are nodes, ducts and pipes are edges. The page reads schematic.json
 * beside it, so another system is another file and not another component.
 * Schema for people and AI agents: labs/tutorial14/bindings/schematic.schema.json.
 */
export type Medium = 'air_supply' | 'air_return' | 'air_outdoor' | 'water_supply' | 'water_return' | 'refrigerant';
export type XY = [number, number];
export type Bind = {
  /** Point of the simulator, for example supply_air_temp_c. */
  sim?: string;
  /** Id in bindings.json. The page finds the device point there. */
  real?: string;
  /** Simulator point that means "running" when it is above zero. Left out: the sim point. */
  active?: string;
  /** Word or number the page itself knows: call or setpoint. */
  status?: string;
};
export type SchematicNode = { id: string; type: string; x: number; y: number; w: number; h: number; label: string; unit?: string; full?: number; at?: XY; primary?: boolean; bind?: Bind };
export type SchematicEdge = { id: string; from: string; to: string; medium: Medium; active?: string; points?: XY[] };
export type SchematicDoc = { version: 1; title: string; note?: string; size: XY; nodes: SchematicNode[]; edges: SchematicEdge[] };

export type RealValue = { value: number | null; name: string; quantity: Quantity; error: string };
/** Everything a drawing may show. Real values are in SI and exist only for points that are bound. */
export type Values = {
  sim: Sample | null;
  real: Record<string, RealValue>;
  status: Record<string, string>;
  running: boolean;
  /** Simulator and device are at the same time of day, so their difference means something. */
  comparable: boolean;
  mode: UnitMode;
};

export function parseSchematic(raw: unknown): SchematicDoc {
  const doc = raw as SchematicDoc;
  if (doc?.version !== 1 || !Array.isArray(doc.nodes) || !Array.isArray(doc.edges)) throw new Error('schematic.json: version 1 with nodes and edges expected');
  const ids = new Set<string>();
  for (const n of doc.nodes) {
    if (!n.id || !n.type || ![n.x, n.y, n.w, n.h].every(Number.isFinite)) throw new Error(`schematic.json: node ${n.id || '?'} needs id, type, x, y, w and h`);
    if (ids.has(n.id)) throw new Error(`schematic.json: two nodes are called ${n.id}`);
    ids.add(n.id);
  }
  for (const e of doc.edges) for (const end of [e.from, e.to]) if (!ids.has(end)) throw new Error(`schematic.json: edge ${e.id} ends at ${end}, which is not a node`);
  return doc;
}

/** Where a duct or pipe meets a node when it comes from the given place. */
export function port(n: SchematicNode, from: XY): XY {
  const [x, y] = from;
  if (y >= n.y && y <= n.y + n.h) return [x < n.x + n.w / 2 ? n.x : n.x + n.w, y];
  if (x >= n.x && x <= n.x + n.w) return [x, y < n.y + n.h / 2 ? n.y : n.y + n.h];
  return [x < n.x ? n.x : n.x + n.w, n.y + n.h / 2];
}

/** Corner points of an edge from border to border. */
export function route(doc: SchematicDoc, e: SchematicEdge): XY[] {
  const a = doc.nodes.find((n) => n.id === e.from)!;
  const b = doc.nodes.find((n) => n.id === e.to)!;
  const between = e.points ?? [];
  const middle = (n: SchematicNode): XY => [n.x + n.w / 2, n.y + n.h / 2];
  return [port(a, between[0] ?? middle(b)), ...between, port(b, between[between.length - 1] ?? middle(a))];
}
export const pathOf = (points: XY[]) => points.map(([x, y], i) => `${i ? 'L' : 'M'}${x} ${y}`).join('');
export const lengthOf = (points: XY[]) => points.slice(1).reduce((sum, [x, y], i) => sum + Math.hypot(x - points[i][0], y - points[i][1]), 0);

export const simOf = (v: Values, point?: string) => (point ? (v.sim?.[point] ?? null) : null);
export const isOn = (v: Values, point?: string) => v.running && (simOf(v, point) ?? 0) > 0.001;
/** A node that only has a real point is left out where that point is not bound: no empty amber boxes. */
export const isShown = (n: SchematicNode, v: Values) => !(n.bind?.real && !n.bind.sim && !v.real[n.bind.real]);

/** Real minus simulated in SI, on the live clock only. */
export function deltaOf(n: SchematicNode, v: Values): number | null {
  const real = n.bind?.real ? (v.real[n.bind.real]?.value ?? null) : null;
  const sim = simOf(v, n.bind?.sim);
  return v.comparable && real !== null && sim !== null ? real - sim : null;
}
