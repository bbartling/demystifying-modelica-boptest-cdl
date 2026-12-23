import { useEffect, useMemo, useRef, type ComponentRef } from 'react';
import { Canvas, useFrame, useThree } from '@react-three/fiber';
import { Grid, Html, OrbitControls } from '@react-three/drei';
import * as THREE from 'three';
import { Bubble } from './Bubble';
import {
  houseBounds,
  normName,
  surfaceCenter,
  type GeometryJson,
  type SurfaceJson,
  type HouseBounds,
} from '../lib/geometry';
import { tempColorC } from '../lib/colors';
import type { EpResults } from '../lib/epResults';
import { epValue, simHourToEpIndex } from '../lib/epResults';
import type { TwinSignals } from '../lib/liveTypes';
import type { UnitMode } from '../lib/units';
import { formatTemp } from '../lib/units';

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

function shellFade(surface: SurfaceJson, zoneFocus: boolean): number {
  if (!zoneFocus) return 1;
  if (surface.type === 'Roof' || surface.type === 'Ceiling') return 0.12;
  if (surface.boundary === 'Outdoors' && surface.type === 'Wall') return 0.2;
  return 0.55;
}

function Shell({
  meshes,
  signals,
  ep,
  epHour,
  focus,
}: {
  meshes: MeshSurf[];
  signals: TwinSignals;
  ep: EpResults | null;
  epHour: number;
  focus: Focus;
}) {
  const group = useRef<THREE.Group>(null);
  const zoneFocus = focus === 'thermostat';
  useFrame(() => {
    if (!group.current) return;
    group.current.children.forEach((child, i) => {
      const mesh = meshes[i];
      if (!mesh) return;
      const t = tempForSurface(mesh.surface, mesh.zoneName, signals, ep, epHour);
      const mat = (child as THREE.Mesh).material as THREE.MeshStandardMaterial;
      const fade = shellFade(mesh.surface, zoneFocus);
      if (t === null) {
        mat.color.set('#3a4555');
        mat.opacity = 0.35 * fade;
      } else {
        mat.color.copy(tempColorC(t));
        const glass = mesh.surface.type === 'Window';
        mat.opacity = (glass ? 0.35 : 0.55) * fade + (glass ? 0.12 : 0.18);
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

function Thermostat({
  position,
  signals,
  unit,
  emphasized,
}: {
  position: [number, number, number];
  signals: TwinSignals;
  unit: UnitMode;
  emphasized: boolean;
}) {
  return (
    <group position={position}>
      <mesh>
        <boxGeometry args={[0.55, 0.38, 0.07]} />
        <meshStandardMaterial
          color="#1a2634"
          emissive={emphasized ? '#3dba9d' : '#000000'}
          emissiveIntensity={emphasized ? 0.35 : 0}
          metalness={0.2}
          roughness={0.55}
        />
      </mesh>
      <Html center distanceFactor={emphasized ? 8 : 11} position={[0, 0, 0.06]} zIndexRange={[100, 0]}>
        <div
          data-testid="thermostat-card"
          style={{
            width: 96,
            background: '#0d3d2c',
            borderRadius: 8,
            padding: 8,
            fontSize: 11,
            textAlign: 'center',
            border: '2px solid #3dba9d',
            boxShadow: '0 8px 24px rgba(0,0,0,.5)',
            pointerEvents: 'none',
          }}
        >
          <div style={{ color: '#8b9bb0', fontSize: 9 }}>Setpt</div>
          <div style={{ fontSize: 18, fontWeight: 700 }}>{formatTemp(signals.setpointC ?? signals.zoneC, unit)}</div>
          <div style={{ color: '#8b9bb0', fontSize: 9, marginTop: 4 }}>Zone Air</div>
          <div style={{ fontSize: 15, fontWeight: 600 }}>{formatTemp(signals.zoneC, unit)}</div>
          <div style={{ fontSize: 9, color: '#a7f3d0', marginTop: 4 }}>
            {signals.heatOn === null ? '—' : signals.heatOn ? 'Heat ON' : 'Heat OFF'}
          </div>
        </div>
      </Html>
    </group>
  );
}

function CameraRig({
  focus,
  bounds,
  thermoPos,
}: {
  focus: Focus;
  bounds: HouseBounds;
  thermoPos: [number, number, number];
}) {
  const { camera } = useThree();
  const controlsRef = useRef<ComponentRef<typeof OrbitControls>>(null);
  const animating = useRef(false);
  const prevFocus = useRef<Focus>(focus);
  const overview = useMemo(() => {
    const [cx, cy, cz] = bounds.center;
    const [sx, sy, sz] = bounds.size;
    const r = Math.max(sx, sz, sy) * 1.45;
    return {
      pos: new THREE.Vector3(cx + r, cy + sy * 0.85 + 2, cz + r * 0.85),
      look: new THREE.Vector3(cx, cy + sy * 0.35, cz),
    };
  }, [bounds]);
  const close = useMemo(() => {
    const [tx, ty, tz] = thermoPos;
    return {
      pos: new THREE.Vector3(tx + 0.95, ty + 0.22, tz + 0.85),
      look: new THREE.Vector3(tx, ty, tz),
    };
  }, [thermoPos]);

  useEffect(() => {
    if (prevFocus.current !== focus) {
      animating.current = true;
      prevFocus.current = focus;
    }
  }, [focus]);

  useFrame((_, dt) => {
    if (!animating.current) {
      if ((window as unknown as { __TWIN_TEST__?: boolean }).__TWIN_TEST__) {
        (window as unknown as { __twinCam?: number[] }).__twinCam = camera.position.toArray();
      }
      return;
    }
    const goal = focus === 'thermostat' ? close : overview;
    camera.position.lerp(goal.pos, 1 - Math.pow(0.0008, dt));
    const ctl = controlsRef.current;
    if (ctl) ctl.target.lerp(goal.look, 1 - Math.pow(0.001, dt));
    else camera.lookAt(goal.look);
    ctl?.update();
    if (camera.position.distanceTo(goal.pos) < 0.08) animating.current = false;
  });

  const [tcx, tcy, tcz] = bounds.center;
  return (
    <OrbitControls
      ref={controlsRef}
      target={[tcx, tcy + bounds.size[1] * 0.35, tcz]}
      enablePan
      maxPolarAngle={Math.PI * 0.48}
      minDistance={2}
      maxDistance={60}
      onStart={() => {
        animating.current = false;
      }}
    />
  );
}

export function HouseScene({
  geometry,
  ep,
  signals,
  unit,
  focus,
  onBackgroundClick,
  onThermostatClick,
  epOverlay,
}: {
  geometry: GeometryJson;
  ep: EpResults | null;
  signals: TwinSignals;
  unit: UnitMode;
  focus: Focus;
  onBackgroundClick: () => void;
  onThermostatClick: () => void;
  epOverlay: boolean;
}) {
  const meshes = useMemo(() => buildMeshes(geometry), [geometry]);
  const bounds = useMemo(() => houseBounds(geometry), [geometry]);
  const [cx, cy, cz] = bounds.center;
  const [sx, sy, sz] = bounds.size;

  const epHour = useMemo(() => {
    if (epOverlay && ep && signals.simHours !== null) return simHourToEpIndex(signals.simHours, ep.meta.hours);
    if (epOverlay && ep && signals.epOverlayHour !== null) return signals.epOverlayHour;
    if (ep && !signals.surfByName.size) return simHourToEpIndex(signals.simHours ?? 0, ep.meta.hours);
    return 0;
  }, [ep, epOverlay, signals]);

  const floor = meshes.find((m) => m.surface.type === 'Floor' && normName(m.zoneName) === 'ZONEONE');
  const south = meshes.find((m) => normName(m.surface.name) === 'SOUTHWALL');
  const north = meshes.find((m) => normName(m.surface.name) === 'NORTHWALL');

  const floorInsideC =
    floor && ep?.surfTemps
      ? epValue(ep.surfTemps, ep.surfIndex.get(normName(floor.surface.name)) ?? -1, epHour, ep.meta.hours)
      : null;
  const insideSouthC =
    south && ep?.surfTemps
      ? epValue(ep.surfTemps, ep.surfIndex.get(normName(south.surface.name)) ?? -1, epHour, ep.meta.hours)
      : signals.zoneC;
  const thermoPos: [number, number, number] = [cx - sx * 0.35, cy + Math.min(1.35, sy * 0.42), cz];
  const gridSize = Math.max(sx, sz) * 1.6;

  const overviewCam = useMemo(() => {
    const r = Math.max(sx, sz, sy) * 1.45;
    return [cx + r, cy + sy * 0.85 + 2, cz + r * 0.85] as [number, number, number];
  }, [bounds, cx, cy, cz, sx, sy, sz]);

  return (
    <Canvas
      camera={{ position: overviewCam, fov: 45, near: 0.1, far: 200 }}
      gl={{ antialias: true, alpha: false }}
      onPointerMissed={() => onBackgroundClick()}
      style={{ width: '100%', height: '100%' }}
    >
      <color attach="background" args={['#0f1419']} />
      <ambientLight intensity={0.5} />
      <directionalLight position={[cx + 8, cy + sy + 6, cz + 6]} intensity={1.15} castShadow />
      <Grid
        position={[cx, bounds.minY - 0.02, cz]}
        args={[gridSize, gridSize]}
        cellSize={1}
        cellThickness={0.45}
        sectionSize={5}
        sectionThickness={0.9}
        fadeDistance={gridSize * 1.2}
        infiniteGrid={false}
        cellColor="#2a3544"
        sectionColor="#3d4a5c"
      />
      <Shell meshes={meshes} signals={signals} ep={ep} epHour={epHour} focus={focus} />
      <Thermostat position={thermoPos} signals={signals} unit={unit} emphasized={focus === 'thermostat'} />
      <group
        data-testid="thermostat-focus"
        onClick={(e) => {
          e.stopPropagation();
          onThermostatClick();
        }}
      >
        <mesh position={[thermoPos[0], thermoPos[1], thermoPos[2] + 0.08]}>
          <boxGeometry args={[0.7, 0.55, 0.12]} />
          <meshBasicMaterial transparent opacity={0} />
        </mesh>
      </group>
      {focus === 'overview' && south && (
        <Bubble
          position={[bounds.center[0] + sx * 0.55, cy + sy * 0.35, cz]}
          anchor={surfaceCenter(south.surface.v)}
          label="Inside Wall"
          valueC={insideSouthC}
          unit={unit}
          muted={insideSouthC === null}
        />
      )}
      {focus === 'overview' && north && (
        <Bubble
          position={[bounds.center[0] - sx * 0.55, cy + sy * 0.35, cz]}
          anchor={surfaceCenter(north.surface.v)}
          label="Outside Wall"
          valueC={null}
          unit={unit}
          muted
          note="outside face not in EP export"
        />
      )}
      {focus === 'overview' && (
      <Bubble
        position={[cx, bounds.minY - 0.35, cz + sz * 0.55]}
        anchor={[cx, bounds.minY, cz]}
        label="Floor"
        valueC={floorInsideC}
        unit={unit}
        muted={floorInsideC === null}
        note={floorInsideC !== null ? 'inside face' : undefined}
      />
      )}
      {focus === 'overview' && (
      <Bubble
        position={[cx + sx * 0.65, cy + sy + 0.6, cz - sz * 0.55]}
        anchor={[cx + sx * 0.5, cy + sy, cz - sz * 0.5]}
        label="Outdoor Air"
        valueC={signals.outdoorC}
        unit={unit}
        muted={signals.outdoorC === null}
      />
      )}
      {focus === 'overview' && (
      <Bubble
        position={[cx - sx * 0.5, cy + sy * 0.55, cz + sz * 0.72]}
        anchor={[cx, cy + sy * 0.35, cz]}
        label="Zone Air"
        valueC={signals.zoneC}
        unit={unit}
        muted={signals.zoneC === null}
      />
      )}
      <CameraRig focus={focus} bounds={bounds} thermoPos={thermoPos} />
    </Canvas>
  );
}