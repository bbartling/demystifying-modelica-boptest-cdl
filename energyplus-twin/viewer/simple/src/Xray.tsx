import { useEffect, useMemo, useRef, useState } from 'react';
import { Canvas, useFrame, useThree } from '@react-three/fiber';
import { Edges, OrbitControls } from '@react-three/drei';
import * as THREE from 'three';
import { type Face, type Model, plain } from './data';
import { get } from './link';
import { points } from './shape';

interface Layer { name: string; mm: number | null; r: number | null; glass: boolean; u?: number; shgc?: number }
interface PartOf { kind: string; construction: string; area_m2: number; count: number }
interface Body { name: string; volume_m3: number | null; floor_m2: number | null; outside_m2: number; window_m2: number; windows: number; glazing: number | null; parts: PartOf[]; own: Record<string, string> }
interface Anatomy { zones: Body[]; constructions: Record<string, { name: string; layers: Layer[]; r: number | null }>; whole: Record<string, string>; exceptions: number }

const COLORS: Record<string, string> = { 'Outside wall': '#d9812e', Window: '#3fa7d6', Door: '#8d5f3c', Roof: '#b8433a', Floor: '#6b7f4e', Ceiling: '#9a7fb8', 'Inside wall': '#8996a8' };
const kindOf = (s: Face) => {
  const t = s.type.toLowerCase(), out = s.boundary?.toLowerCase() === 'outdoors';
  return t === 'wall' ? (out ? 'Outside wall' : 'Inside wall') : t === 'roof' ? (out ? 'Roof' : 'Ceiling') : t === 'ceiling' ? 'Ceiling' : t === 'floor' ? 'Floor' : 'Door';
};

/** A flat face with the openings of its windows. */
function sheet(vertices: number[], holes: number[][] = []) {
  const p = points(vertices), n = new THREE.Vector3();
  p.forEach((a, i) => n.add(new THREE.Vector3().crossVectors(a, p[(i + 1) % p.length])));
  n.normalize();
  const x = p[1].clone().sub(p[0]).normalize(), y = new THREE.Vector3().crossVectors(n, x), o = p[0];
  const flat = (q: THREE.Vector3) => { const d = q.clone().sub(o); return new THREE.Vector2(d.dot(x), d.dot(y)); };
  const shape = new THREE.Shape(p.map(flat));
  holes.forEach((h) => shape.holes.push(new THREE.Path(points(h).map(flat))));
  return { geometry: new THREE.ShapeGeometry(shape).applyMatrix4(new THREE.Matrix4().makeBasis(x, y, n).setPosition(o)), normal: n };
}

interface Piece { kind: string; construction?: string; geometry: THREE.BufferGeometry; normal: THREE.Vector3 }
interface Block { zone: number; middle: THREE.Vector3; size: number; pieces: Piece[] }

function Zone({ block, state, lift, spread, kind, onPick, onKind, onHover }: {
  block: Block; state: 'rest' | 'open' | 'back'; lift: number; spread: number; kind: string | null; onPick: () => void; onKind: (k: string) => void; onHover: (on: boolean) => void;
}) {
  const group = useRef<THREE.Group>(null), k = useRef(0), [warm, setWarm] = useState(false);
  useFrame((_, dt) => {
    k.current += ((state === 'open' ? 1 : 0) - k.current) * (1 - Math.exp(-5 * dt));
    const g = group.current!;
    g.position.y = k.current * lift;
    g.children.forEach((c, i) => c.position.copy(block.pieces[i].normal).multiplyScalar(k.current * spread * (block.pieces[i].kind === 'Window' ? 1.5 : 1))); // the parts move apart, glass the furthest
  });
  return (
    <group ref={group} onPointerOver={(e) => { e.stopPropagation(); setWarm(true); onHover(true); }} onPointerOut={() => { setWarm(false); onHover(false); }}>
      {block.pieces.map((p, i) => {
        const lit = state === 'open', dim = lit && kind !== null && kind !== p.kind;
        return (
          <mesh key={i} geometry={p.geometry} renderOrder={lit ? 2 : 1} onClick={(e) => { if (e.delta > 5) return; e.stopPropagation(); if (lit) onKind(p.kind); else onPick(); }}>
            <meshBasicMaterial color={lit ? COLORS[p.kind] : p.kind === 'Window' ? '#3fa7d6' : '#9fb6dc'} transparent opacity={lit ? (dim ? 0.08 : p.kind === 'Window' ? 0.75 : 0.62) : state === 'back' ? 0.03 : warm ? 0.32 : 0.09} side={THREE.DoubleSide} depthWrite={false} />
            <Edges threshold={1} color={lit ? '#14233b' : '#3b5688'} transparent opacity={state === 'back' ? 0.18 : dim ? 0.25 : lit ? 1 : 0.62} lineWidth={lit ? 1.8 : 1} raycast={() => null} />
          </mesh>
        );
      })}
    </group>
  );
}

function View({ box, target, near }: { box: THREE.Box3; target: THREE.Vector3 | null; near: number }) {
  const { camera, size } = useThree(), controls = useThree((s) => s.controls) as unknown as { target: THREE.Vector3; update: () => void } | null;
  const c = useMemo(() => box.getCenter(new THREE.Vector3()), [box]), going = useRef<{ to: THREE.Vector3; far: number } | null>(null), whole = useRef(1);
  useEffect(() => {
    if (!controls) return;
    const s = box.getSize(new THREE.Vector3()), dir = new THREE.Vector3(0.62, 0.72, 0.7).normalize(), view = camera as THREE.PerspectiveCamera;
    const side = new THREE.Vector3(0, 1, 0).cross(dir).normalize(), up = dir.clone().cross(side), tall = Math.tan(THREE.MathUtils.degToRad(view.fov / 2)) * 0.8;
    whole.current = Math.max(...[0, 1, 2, 3, 4, 5, 6, 7].map((i) => {
      const p = new THREE.Vector3(i & 1 ? 0.5 : -0.5, i & 2 ? 0.5 : -0.5, i & 4 ? 0.5 : -0.5).multiply(s);
      return p.dot(dir) + Math.max(Math.abs(p.dot(up)) / tall, Math.abs(p.dot(side)) / (tall * (size.width / size.height)));
    }));
    view.position.copy(c).addScaledVector(dir, whole.current);
    view.far = s.length() * 20; view.near = s.length() / 100; view.updateProjectionMatrix();
    controls.target.copy(c); controls.update();
  }, [box, c, camera, controls, size.width, size.height]);
  useEffect(() => { going.current = { to: (target ?? c).clone(), far: target ? near : Infinity }; }, [target, c, near]);
  const stop = () => { if (going.current) going.current.far = 0; }; // a turn of the wheel wins
  const dom = useThree((s) => s.gl.domElement);
  useEffect(() => { dom.addEventListener('wheel', stop); return () => dom.removeEventListener('wheel', stop); });
  useFrame((_, dt) => {
    if (!going.current || !controls) return;
    const k = 1 - Math.exp(-4 * dt), step = going.current.to.clone().sub(controls.target).multiplyScalar(k);
    controls.target.add(step); camera.position.add(step); // the camera travels along, so the angle that was chosen stays
    const arm = camera.position.clone().sub(controls.target), far = arm.length(), change = going.current.far ? (Math.min(whole.current, going.current.far) - far) * k : 0;
    camera.position.copy(controls.target).add(arm.setLength(far + change));
    if (step.length() < 0.001 && Math.abs(change) < 0.001) going.current = null;
  });
  return null;
}

const METHODS: Record<string, string> = { ConductionTransferFunction: 'Transfer function', ConductionFiniteDifference: 'Finite difference', MoisturePenetrationDepthConductionTransferFunction: 'With moisture', CombinedHeatAndMoistureFiniteElement: 'Heat and moisture', ThirdOrderBackwardDifference: 'Third order', AnalyticalSolution: 'Analytical', EulerMethod: 'Euler' };
const nice = (v: string) => METHODS[v] ?? v.replace(/([a-z])([A-Z])/g, '$1 $2');
const ft2 = (m: number) => `${Math.round(m * 10.764).toLocaleString('en-US')} ft²`;

/** A cut through the construction: outside on the left, every layer as wide as it is thick. */
function Cut({ layers }: { layers: Layer[] }) {
  return (
    <div className="cut">
      <div>{layers.map((l, i) => <i key={i} style={{ flexGrow: Math.max(4, l.mm ?? 6) }} data-glass={l.glass || undefined} data-tone={i % 3} />)}</div>
      <ol>{layers.map((l, i) => <li key={i}>{l.name}<b>{l.mm ? `${(l.mm / 25.4).toFixed(l.mm < 25 ? 2 : 1)} in` : l.u ? `U ${(l.u / 5.678).toFixed(2)}` : ''}</b></li>)}</ol>
    </div>
  );
}

export default function Xray({ model }: { model: Model }) {
  const [data, setData] = useState<Anatomy | null>(null), [error, setError] = useState('');
  const [zone, setZone] = useState<number | null>(model.zones.length === 1 ? 0 : null), [kind, setKind] = useState<string | null>(null), [hover, setHover] = useState<number | null>(null), [tab, setTab] = useState<'made' | 'heat'>('made');
  useEffect(() => { get<Anatomy>(`${model.id}/anatomy`).then(setData, (e) => setError(e.message)); }, [model.id]);
  const { blocks, box } = useMemo(() => {
    const index = new Map(model.zones.map((z, i) => [z.name.toUpperCase(), i])), out = new Map<number, Piece[]>(), whole = new THREE.Box3(), holes = new Map<string, Face[]>();
    model.windows.forEach((w) => holes.set(w.parent!.toUpperCase(), [...(holes.get(w.parent!.toUpperCase()) ?? []), w]));
    model.surfaces.forEach((s) => {
      const z = index.get(s.zone.toUpperCase());
      if (z === undefined) return;
      const mine = holes.get(s.name.toUpperCase()) ?? [], list = out.get(z) ?? [];
      list.push({ kind: kindOf(s), ...sheet(s.vertices, mine.map((w) => w.vertices)) });
      mine.forEach((w) => list.push({ kind: w.type.toLowerCase() === 'door' ? 'Door' : 'Window', ...sheet(w.vertices) }));
      out.set(z, list);
    });
    const blocks: Block[] = [...out].map(([z, pieces]) => {
      const b = new THREE.Box3();
      pieces.forEach((p) => { p.geometry.computeBoundingBox(); b.union(p.geometry.boundingBox!); });
      whole.union(b);
      return { zone: z, pieces, middle: b.getCenter(new THREE.Vector3()), size: b.getSize(new THREE.Vector3()).length() };
    });
    return { blocks, box: whole };
  }, [model]);
  useEffect(() => () => blocks.forEach((b) => b.pieces.forEach((p) => p.geometry.dispose())), [blocks]);
  const size = box.getSize(new THREE.Vector3()).length(), lift = blocks.length > 1 ? size * 0.16 : 0, open = blocks.find((b) => b.zone === zone);
  const target = useMemo(() => (open && lift ? open.middle.clone().add(new THREE.Vector3(0, lift * 0.6, 0)) : null), [open, lift]);
  const body = zone === null ? null : data?.zones.find((z) => z.name.toUpperCase() === model.zones[zone].name.toUpperCase());
  const sum = (f: (z: Body) => number) => data?.zones.reduce((a, z) => a + f(z), 0) ?? 0;
  const pick = (z: number | null) => { setZone(z); setKind(null); };
  const wall = body ? body.outside_m2 : sum((z) => z.outside_m2), glass = body ? body.window_m2 : sum((z) => z.window_m2);
  const setting = (name: string, key: string, zonal: boolean) => ({ name, value: nice(body?.own[key] || data!.whole[key] || '–'), own: Boolean(zonal && body?.own[key]) });
  return (
    <>
      <div className="xray" style={{ cursor: hover !== null ? 'pointer' : 'grab' }}>
        <Canvas dpr={[1, 2]} camera={{ fov: 28 }} onPointerMissed={() => model.zones.length > 1 && pick(null)}>
          {blocks.map((b) => <Zone key={b.zone} block={b} state={zone === null ? 'rest' : zone === b.zone ? 'open' : 'back'} lift={lift} spread={Math.min(size * 0.035, 2)} kind={kind} onPick={() => pick(b.zone)} onKind={(k) => { setTab('made'); setKind(kind === k ? null : k); }} onHover={(on) => setHover((h) => (on ? b.zone : h === b.zone ? null : h))} />)}
          <OrbitControls makeDefault enableDamping dampingFactor={0.1} maxPolarAngle={1.5} />
          <View box={box} target={target} near={open ? Math.max(size * 0.7, open.size * 5) : 0} />
        </Canvas>
        <p>{hover !== null && hover !== zone ? plain(model.zones[hover].name) : zone === null ? 'Click a room to take it apart' : ''}</p>
      </div>
      <div className="side">
        <select value={zone ?? ''} aria-label="Room" onChange={(e) => pick(e.target.value === '' ? null : Number(e.target.value))}>
          {model.zones.length > 1 && <option value="">Whole building</option>}
          {model.zones.map((z, i) => ({ i, name: plain(z.name) })).sort((a, b) => a.name.localeCompare(b.name, 'en', { numeric: true })).map((z) => <option key={z.i} value={z.i}>{z.name}</option>)}
        </select>
        {error && <p className="error">{error}</p>}
        {data && (
          <>
            <div className="ratio"><div style={{ ['--glass' as string]: `${wall ? (100 * glass) / wall : 0}%` }} /><p><b>{wall ? `${Math.round((100 * glass) / wall)}%` : 'None'}</b>{wall ? 'of the outside wall is glass' : 'No outside wall'}</p></div>
            <dl>
              <div><dt>Windows</dt><dd>{body ? body.windows : sum((z) => z.windows)}</dd></div>
              <div><dt>Outside wall</dt><dd>{ft2(wall)}</dd></div>
              <div><dt>Floor</dt><dd>{ft2(body ? body.floor_m2 ?? 0 : sum((z) => z.floor_m2 ?? 0))}</dd></div>
              {!body && <div><dt>Rooms</dt><dd>{model.zones.length}</dd></div>}
            </dl>
            <div className="switch"><button aria-pressed={tab === 'made'} onClick={() => setTab('made')}>Materials</button><button aria-pressed={tab === 'heat'} onClick={() => setTab('heat')}>Heat</button></div>
            {tab === 'made' ? (body ? (
              <ul className="parts">{body.parts.map((p) => {
                const c = data.constructions[p.construction.toUpperCase()], on = kind === p.kind;
                return (
                  <li key={p.kind + p.construction}>
                    <button aria-expanded={on} onClick={() => setKind(on ? null : p.kind)}><i style={{ background: COLORS[p.kind] }} />{p.kind}<span>{c?.r ? `R-${(c.r * 5.678).toFixed(c.r < 1.5 ? 1 : 0)}` : ft2(p.area_m2)}</span></button>
                    {on && c && <><small>{c.name} · {ft2(p.area_m2)}</small><Cut layers={c.layers} /></>}
                  </li>
                );
              })}</ul>
            ) : <p className="note">Pick a room to see its layers.</p>) : (
              <ul className="heat">{[setting('Through walls', 'conduction', false), setting('Inside air film', 'inside_convection', true), setting('Outside air film', 'outside_convection', true), setting('Room air', 'zone_air', false), setting('Sunlight', 'solar', false)].map((s) => (
                <li key={s.name}><span>{s.name}</span><b>{s.value}</b><em data-own={s.own || undefined}>{s.own ? 'This room' : 'Whole building'}</em></li>
              ))}{data.exceptions > 0 && <li><span>Surfaces with their own method</span><b>{data.exceptions}</b></li>}</ul>
            )}
          </>
        )}
      </div>
    </>
  );
}
