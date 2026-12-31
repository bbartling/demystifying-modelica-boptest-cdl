import { useEffect, useMemo, useRef, useState } from 'react';
import { Canvas, useFrame, useThree, type ThreeEvent } from '@react-three/fiber';
import { Edges, OrbitControls } from '@react-three/drei';
import * as THREE from 'three';
import { at, type Day, degrees, type Model, plain, type Range, roomPoints, sky, tint, type Unit } from './data';
import { build, dispose, type Shape, type Side } from './shape';

const none = () => null;
const ease = (rate: number, dt: number) => 1 - Math.exp(-rate * dt);

/** The walls of one side. They fade while you look at them from outside, so the rooms behind can be seen. */
function Walls({ side, night }: { side: Side; night: number }) {
  const solid = useRef<THREE.MeshStandardMaterial>(null), glass = useRef<THREE.MeshStandardMaterial>(null);
  const look = useMemo(() => new THREE.Vector3(), []);
  useFrame(({ camera }, dt) => {
    camera.getWorldDirection(look);
    look.y = 0;
    const facing = -look.normalize().dot(side.normal) > 0.12, m = solid.current!;
    m.opacity += ((facing ? 0.1 : 1) - m.opacity) * ease(7, dt);
    m.transparent = m.opacity < 0.98;
    m.depthWrite = !m.transparent;
    if (glass.current) glass.current.opacity = 0.12 + 0.45 * m.opacity;
  });
  return (
    <>
      <mesh geometry={side.solid} raycast={none} castShadow receiveShadow>
        <meshStandardMaterial ref={solid} color="#f7f2e8" roughness={0.9} side={THREE.DoubleSide} />
      </mesh>
      {side.glass && (
        <mesh geometry={side.glass} raycast={none}>
          <meshStandardMaterial ref={glass} color="#9cc7dd" emissive="#ffbf6b" emissiveIntensity={night * 1.3} transparent roughness={0.15} side={THREE.DoubleSide} depthWrite={false} />
        </mesh>
      )}
    </>
  );
}

function Room({ geometry, volume, color, on, picked, onHover, onPick }: {
  geometry: THREE.BufferGeometry; volume: THREE.BufferGeometry; color: string; on: boolean; picked: boolean; onHover: (e: ThreeEvent<PointerEvent> | null) => void; onPick: () => void;
}) {
  const air = useRef<THREE.Mesh>(null), grow = useRef(0.001);
  useFrame((_, dt) => {
    grow.current += ((picked ? 1 : on ? 0.35 : 0.001) - grow.current) * ease(9, dt);
    const m = air.current!;
    m.scale.y = grow.current;
    m.position.y = volume.boundingBox!.min.y * (1 - grow.current); // it grows from the floor
    m.visible = grow.current > 0.01;
  });
  useMemo(() => volume.computeBoundingBox(), [volume]);
  return (
    <>
      <mesh geometry={geometry} receiveShadow onPointerMove={(e) => { e.stopPropagation(); onHover(e); }} onPointerOut={() => onHover(null)} onClick={(e) => { e.stopPropagation(); if (e.delta <= 5) onPick(); }}>
        <meshStandardMaterial color={color} roughness={0.95} emissive={color} emissiveIntensity={0.18} />
      </mesh>
      <mesh ref={air} geometry={volume} raycast={none} renderOrder={3}>
        <meshStandardMaterial color={color} transparent opacity={picked ? 0.62 : 0.4} depthWrite={false} emissive={color} emissiveIntensity={0.25} />
        {picked && <Edges threshold={30} color="#2b2a28" lineWidth={1.5} raycast={none} />}
      </mesh>
    </>
  );
}

/** The roof lifts off when the building comes in, and back on when asked. */
function Roof({ geometry, on, height }: { geometry: THREE.BufferGeometry; on: boolean; height: number }) {
  const mesh = useRef<THREE.Mesh>(null), up = useRef(0);
  const [wait, setWait] = useState(true);
  useEffect(() => { const t = setTimeout(() => setWait(false), 900); return () => clearTimeout(t); }, []);
  useFrame((_, dt) => {
    up.current += ((on || wait ? 0 : 1) - up.current) * ease(2.6, dt);
    const m = mesh.current!, k = up.current;
    m.position.y = k * height;
    (m.material as THREE.MeshStandardMaterial).opacity = 1 - k;
    m.visible = k < 0.97;
    m.castShadow = k < 0.3;
  });
  return (
    <mesh ref={mesh} geometry={geometry} raycast={none}>
      <meshStandardMaterial color="#cfc6b8" transparent roughness={0.95} />
    </mesh>
  );
}

function Fit({ shape }: { shape: Shape }) {
  const { camera, size } = useThree();
  const controls = useThree((s) => s.controls) as unknown as { target: THREE.Vector3; update: () => void; minDistance: number; maxDistance: number } | null;
  const wide = size.width > size.height;
  useEffect(() => {
    const view = camera as THREE.PerspectiveCamera, center = shape.box.getCenter(new THREE.Vector3()), s = shape.box.getSize(new THREE.Vector3());
    const dir = new THREE.Vector3(0.45, 0.85, 0.75).normalize(), side = new THREE.Vector3(0, 1, 0).cross(dir).normalize(), up = dir.clone().cross(side);
    const tall = Math.tan(THREE.MathUtils.degToRad(view.fov) / 2), far = Math.max(...[0, 1, 2, 3, 4, 5, 6, 7].map((i) => {
      const p = new THREE.Vector3(i & 1 ? 0.5 : -0.5, i & 2 ? 0.5 : -0.5, i & 4 ? 0.5 : -0.5).multiply(s);
      return p.dot(dir) + Math.max(Math.abs(p.dot(up)) / (tall * 0.66), Math.abs(p.dot(side)) / (tall * view.aspect * 0.8));
    }));
    view.position.copy(center).addScaledVector(dir, far);
    view.near = far / 60;
    view.far = far * 12;
    view.updateProjectionMatrix();
    if (controls) { controls.target.copy(center); controls.minDistance = far * 0.2; controls.maxDistance = far * 2; controls.update(); }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [shape, controls, camera, wide]);
  return null;
}

function Sun({ shape, height, direction, north }: { shape: Shape; height: number; direction: number; north: number }) {
  const light = useRef<THREE.DirectionalLight>(null), r = shape.box.getSize(new THREE.Vector3()).length() * 0.62, c = shape.box.getCenter(new THREE.Vector3());
  const scene = useThree((s) => s.scene), day = THREE.MathUtils.clamp((height + 2) / 14, 0, 1);
  useEffect(() => { const l = light.current!; scene.add(l.target); return () => { scene.remove(l.target); }; }, [scene]);
  const a = THREE.MathUtils.degToRad(direction - north), e = THREE.MathUtils.degToRad(Math.max(height, 7));
  useEffect(() => {
    const l = light.current!;
    l.target.position.copy(c);
    l.target.updateMatrixWorld();
    const s = l.shadow.camera;
    s.left = s.bottom = -r; s.right = s.top = r; s.near = r * 0.2; s.far = r * 5;
    s.updateProjectionMatrix();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [shape]);
  return (
    <>
      <hemisphereLight args={[sky(height), '#cbbfae', 0.55 + 1.35 * day]} />
      <ambientLight intensity={0.75 - 0.25 * day} color="#ffffff" />
      <directionalLight ref={light} castShadow shadow-mapSize={[2048, 2048]} shadow-bias={-0.0006} shadow-normalBias={0.05} shadow-radius={5}
        color={new THREE.Color('#ffb27a').lerp(new THREE.Color('#fff6e6'), THREE.MathUtils.clamp(height / 25, 0, 1))} intensity={2.1 * day}
        position={[c.x + r * 2.4 * Math.cos(e) * Math.sin(a), c.y + r * 2.4 * Math.sin(e), c.z - r * 2.4 * Math.cos(e) * Math.cos(a)]} />
    </>
  );
}

export default function Building({ model, day, t, range, unit, picked, onPick, roof, readings, level, active, light }: {
  model: Model; day: Day | null; t: number; range: Range; unit: Unit; picked: number | null; onPick: (zone: number | null) => void; roof: boolean; readings: (number | null)[] | null; level: number | null; active: boolean; light: { height: number; direction: number };
}) {
  const shape = useMemo(() => build(model, level), [model, level]);
  useEffect(() => () => dispose(shape), [shape]);
  const [hover, setHover] = useState<{ zone: number; x: number; y: number } | null>(null);
  const [touched, setTouched] = useState(false);
  const temps = readings ?? model.zones.map((z) => at(day, roomPoints(day, z).temp, t));
  const night = THREE.MathUtils.clamp((2 - light.height) / 8, 0, 1), size = shape.box.getSize(new THREE.Vector3()).length();
  const c = shape.box.getCenter(new THREE.Vector3());
  return (
    <div className="screen building" data-off={!active || undefined} onPointerDown={() => setTouched(true)} onWheel={() => setTouched(true)} style={{ cursor: hover ? 'pointer' : 'grab' }}>
      <Canvas shadows dpr={[1, 2]} camera={{ fov: 32 }} frameloop={active ? 'always' : 'never'} onPointerMissed={() => onPick(null)} gl={{ antialias: true }}>
        <Sun shape={shape} height={light.height} direction={light.direction} north={model.north} />
        <mesh rotation-x={-Math.PI / 2} position={[c.x, shape.ground - 0.3, c.z]} receiveShadow raycast={none}>
          <circleGeometry args={[size * 3, 64]} />
          <shadowMaterial opacity={0.2} />
        </mesh>
        {shape.around && <mesh geometry={shape.around} raycast={none} castShadow receiveShadow><meshStandardMaterial color="#d9d2c6" roughness={1} side={THREE.DoubleSide} /></mesh>}
        {shape.base && <mesh geometry={shape.base} raycast={none} castShadow receiveShadow><meshStandardMaterial color="#d8d0c2" roughness={1} /></mesh>}
        {shape.inner && <mesh geometry={shape.inner} raycast={none} castShadow receiveShadow><meshStandardMaterial color="#fffaf0" roughness={0.9} side={THREE.DoubleSide} /></mesh>}
        {shape.sides.map((s, i) => <Walls key={i} side={s} night={night} />)}
        {shape.rooms.map((r) => (
          <Room key={r.zone} geometry={r.floor} volume={r.volume} color={tint(temps[r.zone], range)} on={hover?.zone === r.zone} picked={picked === r.zone}
            onHover={(e) => setHover(e && !e.buttons ? { zone: r.zone, x: e.nativeEvent.clientX, y: e.nativeEvent.clientY } : null)} onPick={() => onPick(picked === r.zone ? null : r.zone)} />
        ))}
        {shape.roof && <Roof key={model.id} geometry={shape.roof} on={roof} height={Math.max(6, size * 0.16)} />}
        <OrbitControls makeDefault enableDamping dampingFactor={0.08} autoRotate={!touched} autoRotateSpeed={0.45} maxPolarAngle={1.45} />
        <Fit shape={shape} />
      </Canvas>
      {active && hover && <div className="tip" style={{ left: hover.x, top: hover.y }}>{plain(model.zones[hover.zone].name)} <b>{degrees(temps[hover.zone], unit)}</b></div>}
    </div>
  );
}
