import { useEffect, useMemo, useRef, useState } from 'react';
import { Canvas, useFrame, useThree, type ThreeEvent } from '@react-three/fiber';
import { Edges, Html, OrbitControls, RoundedBox } from '@react-three/drei';
import * as THREE from 'three';
import { at, type Day, degrees, inkOn, type Model, plain, type Range, roomPoints, sky, tint, type Unit } from './data';
import { build, dispose, type Shape, type Side, spotOf } from './shape';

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
  const camera = useThree((s) => s.camera), size = useThree((s) => s.size);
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
    view.near = Math.min(0.2, far / 60);
    view.far = far * 12;
    view.updateProjectionMatrix();
    if (controls) { controls.target.copy(center); controls.minDistance = 0.8; controls.maxDistance = far * 2; controls.update(); }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [shape, controls, camera, wide]);
  return null;
}

type Spot = NonNullable<ReturnType<typeof spotOf>>;
const smooth = (x: number) => x * x * (3 - 2 * x);
/** Goes to the thermostat, and back to where you were. */
function Fly({ to }: { to: Spot | null }) {
  const wide = useThree((s) => s.size.width > 900);
  const camera = useThree((s) => s.camera), controls = useThree((s) => s.controls) as unknown as { target: THREE.Vector3; update: () => void } | null;
  const home = useRef<{ eye: THREE.Vector3; look: THREE.Vector3 } | null>(null), trip = useRef<{ eye: THREE.Vector3[]; look: THREE.Vector3[]; k: number } | null>(null);
  useEffect(() => {
    if (!controls || (!to && !home.current)) return;
    if (to && !home.current) home.current = { eye: camera.position.clone(), look: controls.target.clone() };
    const goal = to ? { eye: to.at.clone().addScaledVector(to.into, 3).add(new THREE.Vector3(0, 0.95, 0)), look: to.at.clone().setY(to.at.y - (wide ? 0.1 : 0.35)) } : home.current!;
    if (to && wide) { // beside the card on the left, not behind it
      const side = new THREE.Vector3(0, 1, 0).cross(to.into).normalize().multiplyScalar(-0.28);
      goal.eye.add(side);
      goal.look.add(side);
    }
    trip.current = { eye: [camera.position.clone(), goal.eye], look: [controls.target.clone(), goal.look], k: 0 };
    if (!to) home.current = null;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [to, camera, controls]);
  useFrame((_, dt) => {
    const t = trip.current;
    if (!t || !controls) return;
    t.k = Math.min(1, t.k + Math.min(dt, 0.05) / 1.1);
    camera.position.lerpVectors(t.eye[0], t.eye[1], smooth(t.k));
    controls.target.lerpVectors(t.look[0], t.look[1], smooth(t.k));
    controls.update();
    if (t.k === 1) trip.current = null;
  });
  return null;
}

/** What hangs on the wall. The arrows are there when a day can be simulated with other setpoints. */
export interface Dial { lamps?: { name: string; on: boolean | null; tone: string }[]; big: string; rows: { name: string; value: string; up?: () => void; down?: () => void; tone: string }[]; note: string; busy: number | null }
function Thermostat({ spot, dial, face }: { spot: Spot; dial: Dial; face: React.RefObject<HTMLDivElement | null> }) {
  const turned = useMemo(() => new THREE.Quaternion().setFromRotationMatrix(new THREE.Matrix4().makeBasis(new THREE.Vector3(0, 1, 0).cross(spot.into).normalize(), new THREE.Vector3(0, 1, 0), spot.into)), [spot]);
  const mine = (e: { stopPropagation: () => void }) => e.stopPropagation();
  return (
    <group position={spot.at} quaternion={turned}>
      <RoundedBox args={[0.62, 0.74, 0.06]} radius={0.028} position={[0, 0, 0.03]} castShadow raycast={none}><meshStandardMaterial color="#fffdf8" emissive="#fffdf8" emissiveIntensity={0.55} roughness={0.5} /></RoundedBox>
      <Html portal={face as React.RefObject<HTMLElement>} transform distanceFactor={0.8} position={[0, 0, 0.064]} zIndexRange={[2, 0]}>
        <div className="dial" onPointerDown={mine} onPointerUp={mine} onClick={mine} onWheel={mine}>
          <b>{dial.big}</b>
          {dial.rows.map((r) => (
            <div key={r.name} data-tone={r.tone}><span>{r.name}</span><strong>{r.value}</strong>{r.up && <><button onClick={r.up} aria-label={`${r.name} warmer`}><svg viewBox="0 0 24 24"><path d="M5 15l7-7 7 7" /></svg></button><button onClick={r.down} aria-label={`${r.name} cooler`}><svg viewBox="0 0 24 24"><path d="M5 9l7 7 7-7" /></svg></button></>}</div>
          ))}
          {dial.lamps && <ul>{dial.lamps.map((l) => <li key={l.name} data-tone={l.on ? l.tone : undefined}><i />{l.name} {l.on === null ? '–' : l.on ? 'on' : 'off'}</li>)}</ul>}
          <p>{dial.busy === null ? dial.note : <><i style={{ width: `${Math.max(4, dial.busy)}%` }} />{dial.lamps ? 'Sending' : 'Simulating'}</>}</p>
        </div>
      </Html>
    </group>
  );
}

/** Puts the temperature tags over their rooms. Larger rooms first; a tag that would cover another one waits until you come closer. */
function Place({ shape, tags, hide }: { shape: Shape; tags: React.RefObject<HTMLDivElement | null>; hide: boolean }) {
  const spots = useMemo(() => shape.rooms.map((r) => {
    r.volume.computeBoundingBox();
    const b = r.volume.boundingBox!, s = b.getSize(new THREE.Vector3());
    return { zone: r.zone, at: b.getCenter(new THREE.Vector3()).setY(b.min.y + 0.6), area: s.x * s.z };
  }).sort((a, b) => b.area - a.area), [shape]);
  const p = useMemo(() => new THREE.Vector3(), []), turn = useRef(0);
  useFrame(({ camera, size }) => {
    if (turn.current++ % 2) return;
    const taken: [number, number][] = [], shown = new Set<string>();
    for (const s of hide ? [] : spots) {
      p.copy(s.at).project(camera);
      const x = ((p.x + 1) / 2) * size.width, y = ((1 - p.y) / 2) * size.height, el = tags.current?.querySelector<HTMLElement>(`[data-zone="${s.zone}"]`);
      if (!el || p.z > 1 || x < 20 || y < 60 || x > size.width - 20 || y > size.height - 60 || taken.some(([a, b]) => Math.abs(a - x) < 58 && Math.abs(b - y) < 32)) continue;
      taken.push([x, y]);
      shown.add(String(s.zone));
      el.style.transform = `translate(${x.toFixed(1)}px, ${y.toFixed(1)}px) translate(-50%, -50%)`;
    }
    tags.current?.querySelectorAll<HTMLElement>('[data-zone]').forEach((el) => { el.style.visibility = shown.has(el.dataset.zone!) ? 'visible' : 'hidden'; });
  });
  return null;
}

/** What EnergyPlus works out where no sensor is. Never drawn like a sensor: an open diamond instead of a filled tag. */
export interface Physics { key: string; name: string; at: THREE.Vector3; value: string }
function Diamonds({ list, chips }: { list: Physics[]; chips: React.RefObject<HTMLDivElement | null> }) {
  const p = useMemo(() => new THREE.Vector3(), []);
  useFrame(({ camera, size }) => chips.current?.querySelectorAll<HTMLElement>('[data-key]').forEach((el) => {
    const s = list.find((x) => x.key === el.dataset.key);
    if (!s) return;
    p.copy(s.at).project(camera);
    el.style.visibility = p.z > 1 ? 'hidden' : 'visible';
    el.style.transform = `translate(${(((p.x + 1) / 2) * size.width).toFixed(1)}px, ${(((1 - p.y) / 2) * size.height).toFixed(1)}px) translate(-50%, -50%)`;
  }));
  return null;
}

/** Draws the building in the part of the screen that a list on the left leaves free. */
function Beside({ list }: { list: boolean }) {
  const camera = useThree((s) => s.camera) as THREE.PerspectiveCamera, { width, height } = useThree((s) => s.size);
  useEffect(() => {
    if (list && width > 900) camera.setViewOffset(width, height, -150, 0, width, height); else camera.clearViewOffset();
  }, [camera, list, width, height]);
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

export const Diamond = () => <svg className="diamond" viewBox="0 0 12 12" aria-hidden="true"><path d="M6 1l5 5-5 5-5-5z" /></svg>;

export default function Building({ model, day, t, range, unit, picked, onPick, roof, readings, says, level, active, light, dial, list, physics, models }: {
  model: Model; day: Day | null; t: number; range: Range; unit: Unit; picked: number | null; onPick: (zone: number | null) => void; roof: boolean; readings: (number | null)[] | null; says?: (v: number) => string; dial: Dial | null; list: boolean; physics: Physics[]; models: (string | null)[] | null; level: number | null; active: boolean; light: { height: number; direction: number };
}) {
  const shape = useMemo(() => build(model, level), [model, level]);
  useEffect(() => () => dispose(shape), [shape]);
  const [hover, setHover] = useState<{ zone: number; x: number; y: number } | null>(null);
  const [touched, setTouched] = useState(false), tags = useRef<HTMLDivElement>(null), chips = useRef<HTMLDivElement>(null), face = useRef<HTMLDivElement>(null); // one fixed place for the face of the thermostat: a place that changes while the page loads leaves it empty
  const spot = useMemo(() => (picked === null ? null : spotOf(model, model.zones[picked].name, shape.thick)), [model, picked, shape]);
  const tag = (z: number) => (temps[z] === null ? '–' : says ? says(temps[z]!) : degrees(temps[z], unit));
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
        <OrbitControls makeDefault enableDamping dampingFactor={0.08} autoRotate={!touched && picked === null} autoRotateSpeed={0.45} maxPolarAngle={1.45} />
        <Fit shape={shape} />
        <Fly to={spot} />
        <Beside list={list} />
        <Place shape={shape} tags={tags} hide={spot !== null} />
        {!spot && <Diamonds list={physics} chips={chips} />}
        {spot && dial && <Thermostat spot={spot} dial={dial} face={face} />}
      </Canvas>
      <div className="face" ref={face} />
      <div className="tags" ref={tags}>{shape.rooms.map((r) => <button key={r.zone} data-zone={r.zone} style={{ background: tint(temps[r.zone], range), color: inkOn(tint(temps[r.zone], range)) }} onClick={() => onPick(r.zone)} aria-label={`${plain(model.zones[r.zone].name)} ${tag(r.zone)}`}>{models?.[r.zone] ? <span><i />{tag(r.zone)}</span> : tag(r.zone)}{models?.[r.zone] && <em><Diamond />{models[r.zone]}</em>}</button>)}</div>
      {!spot && physics.length > 0 && <div className="chips" ref={chips}>{physics.map((p) => <span key={p.key} data-key={p.key}><Diamond /><i>{p.name}</i> <b>{p.value}</b></span>)}</div>}
      {active && hover && !spot && <div className="tip" style={{ left: hover.x, top: hover.y }}>{plain(model.zones[hover.zone].name)} <b>{tag(hover.zone)}</b></div>}
    </div>
  );
}
