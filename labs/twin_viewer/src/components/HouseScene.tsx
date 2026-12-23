import { useMemo, useRef } from 'react';
import { Canvas, useFrame, useThree } from '@react-three/fiber';
import { OrbitControls } from '@react-three/drei';
import * as THREE from 'three';
import { Bubble } from './Bubble';
import { normName, type GeometryJson, type SurfaceJson } from '../lib/geometry';
import { tempColorC } from '../lib/colors';
import type { EpResults } from '../lib/epResults';
import { epValue, simHourToEpIndex } from '../lib/epResults';
import type { TwinSignals } from '../lib/liveTypes';
import type { UnitMode } from '../lib/units';
import { formatTemp } from '../lib/units';
import { Html } from '@react-three/drei';

type Focus = 'overview' | 'thermostat';

type MeshSurf = {
  key: string;
  surface: SurfaceJson;
  zoneName: string;
  positions: Float32Array;
  indices: Uint16Array;
};

function buildMeshes(geo: GeometryJson): MeshSurf[] {
  const out: MeshSurf[] = [];
  for (const zone of geo.zones) {
    for (const s of zone.surfaces) {
      if (!s.v?.length) continue;
      const pts: number[] = [];
      for (let i = 0; i + 2 < s.v.length; i += 3) pts.push(s.v[i], s.v[i + 2], s.v[i + 1]);
      if (pts.length < 9) continue;
      const positions = new Float32Array(pts);
      const n = pts.length / 3;
      const indices =
        n >= 4 ? new Uint16Array([0, 1, 2, 0, 2, 3]) : n === 3 ? new Uint16Array([0, 1, 2]) : new Uint16Array([0, 1, 2]);
      out.push({ key: `${zone.name}:${s.name}`, surface: s, zoneName: zone.name, positions, indices });
    }
  }
  return out;
}

function tempForSurface(
  s: SurfaceJson,
  zoneName: string,
  signals: TwinSignals,
  ep: EpResults | null,
  epHour: number,
): number | null {
  const key = normName(s.name);
  const live = signals.surfByName.get(key);
  if (live !== undefined) return live;
  if (ep?.surfTemps) {
    const idx = ep.surfIndex.get(key);
    const t = epValue(ep.surfTemps, idx ?? -1, epHour, ep.meta.hours);
    if (t !== null) return t;
  }
  if (signals.zoneC !== null && normName(zoneName) === 'ZONEONE') return signals.zoneC;
  return null;
}

function Shell({
  meshes,
  signals,
  ep,
  epHour,
  shellOpacity,
}: {
  meshes: MeshSurf[];
  signals: TwinSignals;
  ep: EpResults | null;
  epHour: number;
  shellOpacity: number;
}) {
  const group = useRef<THREE.Group>(null);
  useFrame(() => {
    if (!group.current) return;
    group.current.children.forEach((child, i) => {
      const mesh = meshes[i];
      if (!mesh) return;
      const t = tempForSurface(mesh.surface, mesh.zoneName, signals, ep, epHour);
      const mat = (child as THREE.Mesh).material as THREE.MeshStandardMaterial;
      if (t === null) {
        mat.color.set('#3a4555');
        mat.opacity = 0.35;
      } else {
        mat.color.copy(tempColorC(t));
        const glass = mesh.surface.type === 'Window';
        mat.opacity = glass ? 0.35 * shellOpacity + 0.15 : 0.55 * shellOpacity + 0.25;
      }
    });
  });

  return (
    <group ref={group}>
      {meshes.map((m) => (
        <mesh key={m.key} castShadow receiveShadow>
          <bufferGeometry>
            <bufferAttribute attach="attributes-position" args={[m.positions, 3]} />
            <bufferAttribute attach="index" args={[m.indices, 1]} />
          </bufferGeometry>
          <meshStandardMaterial transparent side={THREE.DoubleSide} metalness={0.05} roughness={0.85} />
        </mesh>
      ))}
    </group>
  );
}

function Thermostat({ signals, unit, visible }: { signals: TwinSignals; unit: UnitMode; visible: boolean }) {
  if (!visible) return null;
  const pos: [number, number, number] = [5, 1.4, 4];
  return (
    <group position={pos}>
      <mesh>
        <boxGeometry args={[0.5, 0.35, 0.06]} />
        <meshStandardMaterial color="#1a2634" metalness={0.2} roughness={0.6} />
      </mesh>
      <Html center distanceFactor={10} position={[0, 0, 0.05]}>
        <div
          style={{
            width: 90,
            background: '#0d3d2c',
            borderRadius: 6,
            padding: 6,
            fontSize: 10,
            textAlign: 'center',
            border: '1px solid #3dba9d',
          }}
        >
          <div style={{ color: '#8b9bb0' }}>Setpt</div>
          <div style={{ color: '#8b9bb0', fontSize: 9 }}>Zone Air</div>
          <div style={{ fontSize: 16, fontWeight: 700 }}>{formatTemp(signals.zoneC, unit)}</div>
          <div style={{ marginTop: 4, color: '#a7f3d0' }}>{formatTemp(signals.setpointC, unit)}</div>
          <div style={{ fontSize: 9, color: '#8b9bb0' }}>
            {signals.heatOn === null ? '—' : signals.heatOn ? 'Heat ON' : 'Heat OFF'}
          </div>
        </div>
      </Html>
    </group>
  );
}

function CameraRig({ focus }: { focus: Focus }) {
  const { camera } = useThree();
  const target = useMemo(() => new THREE.Vector3(5, 2, 4), []);
  useFrame((_, dt) => {
    const want = focus === 'thermostat' ? new THREE.Vector3(5.8, 2.2, 5.2) : new THREE.Vector3(16, 9, 16);
    const look = focus === 'thermostat' ? target : new THREE.Vector3(5, 2, 4);
    camera.position.lerp(want, 1 - Math.pow(0.001, dt));
    camera.lookAt(look);
  });
  return <OrbitControls target={[5, 2, 4]} enablePan maxPolarAngle={Math.PI * 0.48} minDistance={3} maxDistance={35} />;
}

export function HouseScene({
  geometry,
  ep,
  signals,
  unit,
  focus,
  onFocusThermostat,
  epOverlay,
}: {
  geometry: GeometryJson;
  ep: EpResults | null;
  signals: TwinSignals;
  unit: UnitMode;
  focus: Focus;
  onFocusThermostat: () => void;
  epOverlay: boolean;
}) {
  const meshes = useMemo(() => buildMeshes(geometry), [geometry]);
  const epHour = useMemo(() => {
    if (epOverlay && ep && signals.simHours !== null) return simHourToEpIndex(signals.simHours, ep.meta.hours);
    if (epOverlay && ep && signals.epOverlayHour !== null) return signals.epOverlayHour;
    if (ep && !signals.surfByName.size) return simHourToEpIndex(signals.simHours ?? 0, ep.meta.hours);
    return 0;
  }, [ep, epOverlay, signals]);

  const shellOpacity = focus === 'thermostat' ? 0.25 : 1;

  const floor = meshes.find((m) => m.surface.type === 'Floor' && normName(m.zoneName) === 'ZONEONE');
  const south = meshes.find((m) => normName(m.surface.name) === 'SOUTHWALL');
  const groundC =
    floor && ep?.surfTemps
      ? epValue(ep.surfTemps, ep.surfIndex.get(normName(floor.surface.name)) ?? -1, epHour, ep.meta.hours)
      : null;
  const insideC =
    south && ep?.surfTemps
      ? epValue(ep.surfTemps, ep.surfIndex.get(normName(south.surface.name)) ?? -1, epHour, ep.meta.hours)
      : signals.zoneC;
  const outsideC = signals.outdoorC;

  return (
    <Canvas
      camera={{ position: [16, 9, 16], fov: 45, near: 0.1, far: 200 }}
      gl={{ antialias: true, alpha: false }}
      onPointerMissed={() => onFocusThermostat()}
      style={{ width: '100%', height: '100%' }}
    >
      <color attach="background" args={['#0f1419']} />
      <ambientLight intensity={0.45} />
      <directionalLight position={[12, 18, 8]} intensity={1.1} castShadow />
      <Shell meshes={meshes} signals={signals} ep={ep} epHour={epHour} shellOpacity={shellOpacity} />
      <Thermostat signals={signals} unit={unit} visible />
      <group
        onClick={(e) => {
          e.stopPropagation();
          onFocusThermostat();
        }}
      >
        <mesh position={[5, 1.4, 4.1]}>
          <boxGeometry args={[0.55, 0.4, 0.02]} />
          <meshBasicMaterial transparent opacity={0} />
        </mesh>
      </group>
      <Bubble position={[11.5, 2.5, 4]} anchor={[10, 1.5, 4]} label="Inside Wall" valueC={insideC} unit={unit} muted={insideC === null} />
      <Bubble position={[-0.8, 2.5, 4]} anchor={[0, 1.5, 4]} label="Outside Wall" valueC={null} unit={unit} muted />
      <Bubble position={[5, -0.4, 4]} anchor={[5, 0, 4]} label="Ground" valueC={groundC} unit={unit} muted={groundC === null} />
      <Bubble
        position={[5, 6.5, 4]}
        anchor={[5, 5, 4]}
        label="Outdoor Air"
        valueC={outsideC}
        unit={unit}
        muted={outsideC === null}
      />
      <Bubble position={[2, 4.5, 0.5]} anchor={[5, 3, 1]} label="Zone Air" valueC={signals.zoneC} unit={unit} muted={signals.zoneC === null} />
      <CameraRig focus={focus} />
    </Canvas>
  );
}