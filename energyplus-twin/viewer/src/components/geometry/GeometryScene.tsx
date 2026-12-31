import { useEffect, useLayoutEffect, useMemo } from 'react';
import { Canvas, useThree, type ThreeEvent } from '@react-three/fiber';
import { Line, OrbitControls } from '@react-three/drei';
import * as THREE from 'three';
import { type Batch, bounds, type faultsOf, zoneTriangles } from '../../lib/geometryModel';
import { colorOf } from './colors';

const buffer = (positions: Float32Array) => {
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.BufferAttribute(positions, 3));
  g.computeVertexNormals();
  return g;
};

export function useBuffer(positions: Float32Array) {
  const made = useMemo(() => buffer(positions), [positions]);
  useEffect(() => () => made.dispose(), [made]);
  return made;
}

function Part({ batch, onPick }: { batch: Batch; onPick: (zone: number) => void }) {
  const faces = useBuffer(batch.positions);
  const lines = useBuffer(batch.lines);
  const { color, opacity } = colorOf(batch.category);
  const click = (e: ThreeEvent<MouseEvent>) => {
    e.stopPropagation();
    if (e.delta <= 4 && e.faceIndex != null) onPick(batch.zoneOfTriangle[e.faceIndex]); // a drag turns the view and picks nothing
  };
  return (
    <>
      <mesh geometry={faces} onClick={click}>
        <meshLambertMaterial color={color} transparent={opacity < 0.9} opacity={opacity} side={THREE.DoubleSide} polygonOffset polygonOffsetFactor={1} polygonOffsetUnits={1} depthWrite={opacity >= 0.9} />
      </mesh>
      <lineSegments geometry={lines}>
        <lineBasicMaterial color="#3b4450" />
      </lineSegments>
    </>
  );
}

function Highlight({ batches, zone, color }: { batches: Batch[]; zone: number; color: string }) {
  const positions = useMemo(() => zoneTriangles(batches, zone), [batches, zone]);
  const faces = useBuffer(positions);
  return (
    <mesh geometry={faces} renderOrder={2} raycast={() => null}>
      {/* drawn over everything, so that a zone inside the building shows too */}
      <meshBasicMaterial color={color} transparent opacity={0.4} depthTest={false} depthWrite={false} side={THREE.DoubleSide} />
    </mesh>
  );
}

/** Always over everything and in the colour of a warning, with thick lines: an open edge is small. */
function Faults({ faults, color }: { faults: ReturnType<typeof faultsOf>; color: string }) {
  const faces = useBuffer(faults.faces);
  return (
    <>
      <mesh geometry={faces} renderOrder={3} raycast={() => null}>
        <meshBasicMaterial color={color} transparent opacity={0.35} depthTest={false} depthWrite={false} side={THREE.DoubleSide} />
      </mesh>
      {faults.edges.map((e, i) => <Line key={i} points={e} color={color} lineWidth={4} depthTest={false} renderOrder={4} raycast={() => null} />)}
    </>
  );
}

/** Looks at the whole building once for each shape; turning and zooming are kept while one floor or zone is picked. */
export function Fit({ center, radius, shape, corners }: { center: [number, number, number]; radius: number; shape: string; corners?: [number, number, number][] }) {
  const { camera, size, invalidate } = useThree();
  const controls = useThree((s) => s.controls) as unknown as { target: THREE.Vector3; update: () => void } | null;
  useLayoutEffect(() => {
    const view = camera as THREE.PerspectiveCamera;
    const half = Math.tan(THREE.MathUtils.degToRad(view.fov) / 2) * Math.min(1, size.width / size.height);
    const direction = new THREE.Vector3(0.55, 0.6, 0.75).normalize();
    let distance = (radius / Math.sin(Math.atan(half))) * 1.02;
    if (corners) { // as near as the corners allow, for a small picture
      const side = new THREE.Vector3(0, 1, 0).cross(direction).normalize(), up = direction.clone().cross(side), tall = Math.tan(THREE.MathUtils.degToRad(view.fov) / 2);
      distance = 1.08 * Math.max(...corners.map((c) => { const p = new THREE.Vector3(...c).sub(new THREE.Vector3(...center)); return p.dot(direction) + Math.max(Math.abs(p.dot(up)) / tall, Math.abs(p.dot(side)) / (tall * size.width / size.height)); }));
    }
    view.position.set(...center).addScaledVector(direction, distance);
    view.near = distance / 100;
    view.far = distance * 10;
    view.updateProjectionMatrix();
    view.lookAt(...center);
    controls?.target.set(...center);
    controls?.update();
    invalidate();
    // center and radius change with the floor; the view does not follow those.
    // oxlint-disable-next-line react/exhaustive-deps
  }, [shape, controls, size.width, size.height]);
  return null;
}

export default function GeometryScene({ batches, shape, zone, highlight, faults, warn, onPick, onLost }: {
  batches: Batch[]; shape: string; zone: number; highlight: string; faults: ReturnType<typeof faultsOf>; warn: string; onPick: (zone: number) => void; onLost: () => void;
}) {
  const around = useMemo(() => bounds(batches), [batches]);
  return (
    <Canvas frameloop="demand" dpr={[1, 2]} camera={{ fov: 35 }} onCreated={({ gl }) => gl.domElement.addEventListener('webglcontextlost', onLost)}>
      <ambientLight intensity={1.5} />
      <directionalLight position={[3, 6, 4]} intensity={1.4} />
      {batches.map((b) => <Part key={b.category} batch={b} onPick={onPick} />)}
      {zone >= 0 && <Highlight batches={batches} zone={zone} color={highlight} />}
      {faults.faces.length > 0 && <Faults faults={faults} color={warn} />}
      <OrbitControls makeDefault />
      <Fit center={around.center} radius={around.radius} shape={shape} />
    </Canvas>
  );
}
