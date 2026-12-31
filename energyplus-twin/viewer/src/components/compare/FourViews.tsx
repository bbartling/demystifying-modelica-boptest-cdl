import { type RefObject, useEffect, useMemo, useRef } from 'react';
import { Canvas, useFrame, useThree } from '@react-three/fiber';
import { Line, OrbitControls } from '@react-three/drei';
import * as THREE from 'three';
import { type Batch, bounds, zoneTriangles } from '../../lib/geometryModel';
import { PANELS, type Panel } from '../../lib/comparison';
import { Fit, useBuffer } from '../geometry/GeometryScene';

/** Colour and pattern of each zone, in the order of the zones of the geometry. */
export type Paint = Record<Panel, { color: string; pattern: number }[]>;

const VERTEX = `attribute vec3 tint; attribute float mark; varying vec3 vTint; varying float vMark; varying float vLight;
void main() { vTint = tint; vMark = mark; vLight = 0.74 + 0.26 * abs(dot(normalize(normal), normalize(vec3(0.35, 0.85, 0.5)))); gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }`;
const FRAGMENT = `uniform float ratio; varying vec3 vTint; varying float vMark; varying float vLight;
void main() {
  vec2 p = gl_FragCoord.xy / ratio; float on = 0.0; int m = int(vMark + 0.5);
  if (m == 1) on = step(mod(p.x - p.y, 9.0), 2.0);
  if (m == 2) on = max(step(mod(p.x - p.y, 10.0), 1.6), step(mod(p.x + p.y, 10.0), 1.6));
  if (m == 3) on = step(length(mod(p, 9.0) - 4.5), 2.6);
  if (m == 4) on = step(mod(p.x + p.y, 12.0), 5.0);
  if (m == 5) on = step(mod(p.y, 12.0), 1.2);
  if (m == 6 && mod(p.x, 8.0) > 1.2) discard;
  if (m == 7) on = step(mod(p.x, 8.0), 2.0);
  if (m == 8) on = step(mod(p.y, 9.0), 4.0);
  gl_FragColor = vec4(mix(vTint * vLight, vec3(0.08, 0.09, 0.11), on * 0.8), 1.0);
}`;

function One({ positions, zoneOf, paint }: { positions: Float32Array; zoneOf: Int32Array; paint: Paint[Panel] }) {
  const shape = useBuffer(positions);
  const dpr = useThree((s) => s.viewport.dpr), invalidate = useThree((s) => s.invalidate);
  const material = useMemo(() => new THREE.ShaderMaterial({ vertexShader: VERTEX, fragmentShader: FRAGMENT, uniforms: { ratio: { value: 1 } }, side: THREE.DoubleSide, polygonOffset: true, polygonOffsetFactor: 1, polygonOffsetUnits: 1 }), []);
  useEffect(() => () => material.dispose(), [material]);
  useEffect(() => { material.uniforms.ratio.value = dpr; }, [material, dpr]);
  useEffect(() => {
    const n = positions.length / 3;
    if (!shape.getAttribute('tint')) {
      shape.setAttribute('tint', new THREE.BufferAttribute(new Float32Array(n * 3), 3));
      shape.setAttribute('mark', new THREE.BufferAttribute(new Float32Array(n), 1));
    }
    const tint = shape.getAttribute('tint') as THREE.BufferAttribute, mark = shape.getAttribute('mark') as THREE.BufferAttribute;
    const parts = paint.map((p) => [...[1, 3, 5].map((i) => parseInt(p.color.slice(i, i + 2), 16) / 255), p.pattern]);
    zoneOf.forEach((z, t) => {
      const [r, g, b, m] = parts[z] ?? [0.6, 0.6, 0.6, 6];
      for (let v = 3 * t; v < 3 * t + 3; v++) { tint.setXYZ(v, r, g, b); mark.setX(v, m); }
    });
    tint.needsUpdate = mark.needsUpdate = true;
    invalidate();
  }, [shape, positions, zoneOf, paint, invalidate]);
  return <mesh geometry={shape} material={material} />;
}

/** One scene and one camera, drawn four times: the views can not come apart. */
function Quarters({ groups }: { groups: RefObject<(THREE.Group | null)[]> }) {
  useFrame(({ gl, scene, camera, size }) => {
    const w = size.width / 2, h = size.height / 2;
    gl.setScissorTest(true);
    PANELS.forEach((_, i) => {
      const x = (i % 2) * w, y = i < 2 ? h : 0;
      groups.current?.forEach((g, n) => { if (g) g.visible = n === i; });
      gl.setViewport(x, y, w, h);
      gl.setScissor(x, y, w, h);
      gl.render(scene, camera);
    });
    gl.setScissorTest(false);
  }, 1);
  return null;
}

function Picker({ pick, positions, zoneOf }: { pick: RefObject<((x: number, y: number) => number) | null>; positions: Float32Array; zoneOf: Int32Array }) {
  const camera = useThree((s) => s.camera), shape = useBuffer(positions);
  useEffect(() => {
    const ray = new THREE.Raycaster(), body = new THREE.Mesh(shape, new THREE.MeshBasicMaterial({ side: THREE.DoubleSide }));
    pick.current = (x, y) => { // 0 to 1 over the whole picture; each quarter shows the same building
      ray.setFromCamera(new THREE.Vector2(((x * 2) % 1) * 2 - 1, 1 - ((y * 2) % 1) * 2), camera);
      const hit = ray.intersectObject(body, false)[0];
      return hit?.faceIndex != null ? zoneOf[hit.faceIndex] : -1;
    };
    return () => { pick.current = null; body.material.dispose(); };
  }, [camera, shape, zoneOf, pick]);
  return null;
}

export default function FourViews({ batches, shape, paint, zone, line, mark, onPick, onLost }: { batches: Batch[]; shape: string; paint: Paint; zone: number; line: string; mark: string; onPick: (zone: number) => void; onLost: () => void }) {
  const around = useMemo(() => bounds(batches), [batches]);
  const { positions, zoneOf, edges } = useMemo(() => {
    const solid = batches.filter((b) => b.category !== 'shading' && b.category !== 'window');
    const join = (parts: Float32Array[]) => { const out = new Float32Array(parts.reduce((n, p) => n + p.length, 0)); let at = 0; for (const p of parts) { out.set(p, at); at += p.length; } return out; };
    const positions = join(solid.map((b) => b.positions)), a = new THREE.Vector3(), b = new THREE.Vector3(), c = new THREE.Vector3();
    for (let i = 0; i < positions.length; i += 9) { // two zones share a wall; each side is moved a little into its own zone, so that both colours can be seen
      a.fromArray(positions, i);
      const n = b.fromArray(positions, i + 3).sub(a).cross(c.fromArray(positions, i + 6).sub(a)).normalize().multiplyScalar(-0.05);
      for (let v = i; v < i + 9; v += 3) { positions[v] += n.x; positions[v + 1] += n.y; positions[v + 2] += n.z; }
    }
    return { positions, zoneOf: Int32Array.from(solid.flatMap((b) => [...b.zoneOfTriangle])), edges: join(batches.map((b) => b.lines)) };
  }, [batches]);
  const outline = useMemo(() => {
    if (zone < 0) return null;
    const g = new THREE.BufferGeometry();
    g.setAttribute('position', new THREE.BufferAttribute(zoneTriangles(batches, zone), 3));
    const e = new THREE.EdgesGeometry(g, 1), p = e.getAttribute('position');
    const out = Array.from({ length: p.count }, (_, i) => [p.getX(i), p.getY(i), p.getZ(i)] as [number, number, number]);
    g.dispose();
    e.dispose();
    return out.length ? out : null;
  }, [batches, zone]);
  const corners = useMemo(() => {
    const low = [Infinity, Infinity, Infinity], high = [-Infinity, -Infinity, -Infinity];
    positions.forEach((v, i) => { low[i % 3] = Math.min(low[i % 3], v); high[i % 3] = Math.max(high[i % 3], v); });
    return positions.length ? Array.from({ length: 8 }, (_, i) => [0, 1, 2].map((a) => (i >> a & 1 ? high : low)[a]) as [number, number, number]) : undefined;
  }, [positions]);
  const lines = useBuffer(edges);
  const groups = useRef<(THREE.Group | null)[]>([]), pick = useRef<((x: number, y: number) => number) | null>(null), down = useRef([0, 0]);
  return (
    <div className="cmp-canvas" onPointerDown={(e) => { down.current = [e.clientX, e.clientY]; }} onClick={(e) => {
      if (Math.hypot(e.clientX - down.current[0], e.clientY - down.current[1]) > 4) return; // a drag turns the view
      const r = e.currentTarget.getBoundingClientRect(), hit = pick.current?.((e.clientX - r.left) / r.width, (e.clientY - r.top) / r.height) ?? -1;
      if (hit >= 0) onPick(hit);
    }}>
      <Canvas frameloop="demand" dpr={[1, 2]} camera={{ fov: 35 }} onCreated={({ gl }) => gl.domElement.addEventListener('webglcontextlost', onLost)}>
        {PANELS.map((p, i) => <group key={p} ref={(g) => { groups.current[i] = g; }}><One positions={positions} zoneOf={zoneOf} paint={paint[p]} /></group>)}
        <lineSegments geometry={lines}><lineBasicMaterial color={line} /></lineSegments>
        {outline && <Line segments points={outline} color={mark} lineWidth={3} depthTest={false} renderOrder={4} />}
        <OrbitControls makeDefault />
        <Fit center={around.center} radius={around.radius} shape={shape} corners={corners} />
        <Picker pick={pick} positions={positions} zoneOf={zoneOf} />
        <Quarters groups={groups} />
      </Canvas>
    </div>
  );
}
