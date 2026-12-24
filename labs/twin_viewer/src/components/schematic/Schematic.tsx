import { isOn, isShown, lengthOf, pathOf, route, type SchematicDoc, type SchematicEdge, type Values } from '../../lib/schematic';
import { drawingOf } from './nodes';

const SPACING = 56;
const SPEED = 90; // drawing units per second
/** Nodes that hold other nodes lie under the ducts. */
const HOLDERS = ['air_handler', 'zone'];

/** Duct or pipe. Arrows run along it while its flow point is above zero. */
function Edge({ doc, edge, values }: { doc: SchematicDoc; edge: SchematicEdge; values: Values }) {
  const points = route(doc, edge);
  const path = pathOf(points);
  const moving = isOn(values, edge.active);
  const air = edge.medium.startsWith('air');
  const width = air ? 50 : edge.medium === 'refrigerant' ? 7 : 13;
  const seconds = lengthOf(points) / SPEED;
  const arrows = moving ? Math.max(1, Math.round(lengthOf(points) / SPACING)) : 0;
  const k = air ? 1 : 0.45;
  return (
    <g className={`edge ${edge.medium}`} data-testid={`edge-${edge.id}`} data-moving={moving}>
      <path d={path} className="wall" strokeWidth={width + 4} />
      <path d={path} className="fluid" strokeWidth={width} />
      {Array.from({ length: arrows }, (_, i) => (
        <path key={i} d={`M${-7 * k} ${-11 * k}L${5 * k} 0L${-7 * k} ${11 * k}`} className="arrow">
          <animateMotion dur={`${seconds.toFixed(2)}s`} begin={`${((-i * seconds) / arrows).toFixed(2)}s`} repeatCount="indefinite" rotate="auto" path={path} />
        </path>
      ))}
    </g>
  );
}

/** Draws any schematic.json. It knows no building, only node types and media. */
export function Schematic({ doc, values }: { doc: SchematicDoc; values: Values }) {
  const nodes = doc.nodes.filter((n) => isShown(n, values));
  const draw = (holders: boolean) => nodes.filter((n) => HOLDERS.includes(n.type) === holders).map((n) => {
    const Drawing = drawingOf(n.type);
    return <g key={n.id} data-node={n.type}><Drawing node={n} values={values} /></g>;
  });
  return (
    <svg viewBox={`0 0 ${doc.size[0]} ${doc.size[1]}`} className="schematic" role="img" aria-label={doc.title} data-testid="schematic" data-call={values.running ? values.status.call : undefined}>
      <defs><filter id="unit-glow" x="-60%" y="-20%" width="220%" height="140%"><feGaussianBlur stdDeviation="6" /></filter></defs>
      {draw(true)}
      {doc.edges.map((e) => <Edge key={e.id} doc={doc} edge={e} values={values} />)}
      {draw(false)}
      {doc.note && <text x={doc.size[0] / 2} y={doc.size[1] - 7} textAnchor="middle" className="tiny">{doc.note}</text>}
    </svg>
  );
}
