import { useEffect, useMemo, useRef, type ComponentRef } from 'react';
import { Canvas, useFrame, useThree } from '@react-three/fiber';
import { Grid, Html, OrbitControls } from '@react-three/drei';
import * as THREE from 'three';
import { Bubble } from './Bubble';
import { SetpointStepper } from './SetpointStepper';
import { activeSetpoint, centerOf } from '../lib/setpoints';
import { insideShift, overviewCamera, placePin, type PinId, type PinPlace, type PinSpec } from '../lib/pins';
import {
  houseBounds,
  normName,
  type GeometryJson,
  type SurfaceJson,
  type HouseBounds,
  epToThree,
} from '../lib/geometry';
import { tempColorC } from '../lib/colors';
import { surfaceTypeColor } from '../lib/surfaceColors';
import type { EpResults } from '../lib/epResults';
import { epValue, simHourToEpIndex } from '../lib/epResults';
import type { TwinSignals } from '../lib/liveTypes';
import type { UnitMode } from '../lib/units';
import { formatTemp } from '../lib/units';
import type { ThemeMode } from '../lib/theme';
import { cssVar } from '../lib/themeVars';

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
      for (let i = 0; i + 2 < s.v.length; i += 3) pts.push(...epToThree(s.v.slice(i, i + 3)));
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

function heatMapped(signals: TwinSignals, ep: EpResults | null, epHour: number, meshes: MeshSurf[]): boolean {
  if (signals.status !== 'running') return false;
  if (signals.zoneC !== null || signals.surfByName.size > 0) return true;
  if (!ep?.surfTemps) return false;
  return meshes.some((m) => {
    const idx = ep.surfIndex.get(normName(m.surface.name)) ?? -1;
    return epValue(ep.surfTemps, idx, epHour, ep.meta.hours) !== null;
  });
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
  const mapped = heatMapped(signals, ep, epHour, meshes);
  useFrame(() => {
    if (!group.current) return;
    group.current.children.forEach((child, i) => {
      const mesh = meshes[i];
      if (!mesh) return;
      const t = mapped ? tempForSurface(mesh.surface, mesh.zoneName, signals, ep, epHour) : null;
      const mat = (child as THREE.Mesh).material as THREE.MeshStandardMaterial;
      const fade = shellFade(mesh.surface, zoneFocus);
      if (t === null) {
        const base = surfaceTypeColor(mesh.surface);
        mat.color.copy(base.color);
        mat.opacity = base.opacity * fade;
      } else {
        mat.color.copy(tempColorC(t));
        const glass = mesh.surface.type === 'Window';
        mat.opacity = (glass ? 0.45 : 0.88) * fade + (glass ? 0.12 : 0.08);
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
          <meshStandardMaterial transparent depthWrite={false} side={THREE.DoubleSide} metalness={0.05} roughness={0.85} />
        </mesh>
      ))}
    </group>
  );
}

export type ThermostatControls = {
  heatSp: number;
  coolSp: number | null;
  single: boolean;
  started: boolean;
  onZoneSetpoint: (c: number) => void;
  applied: boolean;
  call: 'heat' | 'cool' | 'none' | null;
  relay: string | null;
  onSetpoint: (which: 'heat' | 'cool', c: number) => void;
  /** Field sensor beside the simulated zone temperature. Left out: the page has none. */
  realC?: number | null;
  /** The page shows its own thermostat panel, so the tag on the wall is not needed. */
  hideTag?: boolean;
};

const callText = { heat: 'HEATING CALL', cool: 'COOLING CALL', none: 'SATISFIED' };
const callColor = { heat: '#ff8a4c', cool: '#5bb8ff', none: '#3dba9d' };

/** Wall thermostat on the inside of the west wall: a small tag from outside, a usable face when focused. */
function Thermostat({
  position,
  signals,
  unit,
  focused,
  controls,
  portal,
  onOpen,
}: {
  position: [number, number, number];
  signals: TwinSignals;
  unit: UnitMode;
  focused: boolean;
  controls: ThermostatControls;
  portal: React.RefObject<HTMLElement>;
  onOpen: () => void;
}) {
  const call = controls.call;
  const accent = call ? callColor[call] : '#3dba9d';
  const shown = activeSetpoint({ heat: controls.heatSp, cool: controls.coolSp }, call);
  const tag = useRef<HTMLButtonElement>(null);
  useFrame(({ camera, size }) => {
    if (!tag.current) return;
    const x = ((new THREE.Vector3(...position).project(camera).x + 1) / 2) * size.width;
    tag.current.style.transform = `translateX(${insideShift(x, tag.current.offsetWidth / 2, size.width).toFixed(1)}px)`;
  });
  return (
    <group position={position} rotation={[0, Math.PI / 2, 0]}>
      <mesh
        data-testid="thermostat-body"
        onClick={(e) => {
          e.stopPropagation();
          onOpen();
        }}
        onPointerOver={(e) => {
          e.stopPropagation();
          document.body.style.cursor = 'pointer';
        }}
        onPointerOut={() => {
          document.body.style.cursor = '';
        }}
      >
        <boxGeometry args={focused ? [1.26, 0.92, 0.06] : [0.72, 0.54, 0.08]} />
        <meshStandardMaterial color={focused ? '#dfe5ea' : '#f2f6fa'} emissive={focused ? '#000000' : '#2a6b4a'} emissiveIntensity={focused ? 0 : 0.35} roughness={0.55} metalness={0.08} />
      </mesh>
      {!focused && (
        <mesh position={[0, 0, 0.045]} onClick={(e) => { e.stopPropagation(); onOpen(); }}>
          <boxGeometry args={[0.76, 0.58, 0.02]} />
          <meshStandardMaterial color="#3dba9d" transparent opacity={0.85} />
        </mesh>
      )}
      {focused ? (
        <Html key="face" portal={portal} transform distanceFactor={1.38} position={[0, 0, 0.04]} zIndexRange={[15, 11]}>
          <div
            data-testid="thermostat-card"
            style={{
              width: 340,
              boxSizing: 'border-box',
              background: 'var(--thermo-surface)',
              color: 'var(--text)',
              borderRadius: 14,
              border: `3px solid ${accent}`,
              padding: '12px 16px',
              textAlign: 'center',
              userSelect: 'none',
            }}
          >
            <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12, color: 'var(--muted)' }}>
              <span>Zone air</span>
              <span style={{ color: accent, fontWeight: 700 }}>{call ? callText[call] : controls.started ? 'WAITING FOR DATA' : 'NOT STARTED'}</span>
            </div>
            {controls.realC === undefined ? (
              <div style={{ fontSize: 50, fontWeight: 700, lineHeight: 1.15 }}>{formatTemp(signals.zoneC, unit)}</div>
            ) : (
              <div style={{ display: 'flex', justifyContent: 'space-around', alignItems: 'baseline', lineHeight: 1.3 }}>
                <span className="sim" style={{ fontSize: 40 }}>{formatTemp(signals.zoneC, unit)}</span>
                <span className="real" style={{ fontSize: 32 }}>{formatTemp(controls.realC, unit)}</span>
              </div>
            )}
            <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 8, marginTop: 4 }}>
              {controls.single && controls.coolSp !== null ? (
                <>
                  <SetpointStepper large id="face-zone-sp" label="Set to" color="#3dba9d" unit={unit} valueC={centerOf({ heat: controls.heatSp, cool: controls.coolSp })} onChange={controls.onZoneSetpoint} />
                  <span style={{ fontSize: 13 }}>
                    <span style={{ color: '#ff8a4c' }}>Heat {formatTemp(controls.heatSp, unit)}</span> / <span style={{ color: '#5bb8ff' }}>Cool {formatTemp(controls.coolSp, unit)}</span>
                  </span>
                </>
              ) : (
                <>
              <SetpointStepper large id="face-heat-sp" label="Heat to" color="#ff8a4c" unit={unit} valueC={controls.heatSp} onChange={(c) => controls.onSetpoint('heat', c)} />
              {controls.coolSp !== null && (
                <SetpointStepper large id="face-cool-sp" label="Cool to" color="#5bb8ff" unit={unit} valueC={controls.coolSp} onChange={(c) => controls.onSetpoint('cool', c)} />
              )}
                </>
              )}
            </div>
            <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12, marginTop: 10, color: 'var(--muted)' }}>
              <span>{controls.applied ? 'Setpoint in use' : controls.started ? 'Sending setpoint…' : 'Press Start to run the house'}</span>
              <span>{controls.relay}</span>
            </div>
          </div>
        </Html>
      ) : controls.hideTag ? null : (
        <Html key="tag" portal={portal} center position={[0, 0, 0.06]} zIndexRange={[15, 11]}>
          <button
            ref={tag}
            type="button"
            onClick={onOpen}
            style={{
              background: 'var(--thermo-surface)',
              color: 'var(--text)',
              border: `2px solid ${accent}`,
              borderRadius: 8,
              padding: '5px 9px',
              fontSize: 12,
              whiteSpace: 'nowrap',
              cursor: 'pointer',
              fontFamily: 'inherit',
              textAlign: 'left',
            }}
          >
            <span style={{ color: 'var(--muted)' }}>Thermostat</span>{' '}
            <span data-testid="tag-sp" style={{ color: 'var(--text)' }}>
              {shown.label} <strong style={{ color: 'var(--text)' }}>{formatTemp(shown.c, unit)}</strong>
            </span>
            {call && <div style={{ color: accent, fontSize: 10, fontWeight: 700 }}>{callText[call]}</div>}
          </button>
        </Html>
      )}
    </group>
  );
}

function CameraRig({
  spin,
  focus,
  resets,
  bounds,
  thermoPos,
}: {
  spin: boolean;
  focus: Focus;
  resets: number;
  bounds: HouseBounds;
  thermoPos: [number, number, number];
}) {
  const { camera, size } = useThree();
  const narrow = overviewCamera(bounds, size.width / Math.max(1, size.height));
  const moved = useRef(false); // by hand. Then a window that turns does not move the camera
  const controlsRef = useRef<ComponentRef<typeof OrbitControls>>(null);
  const animating = useRef(false);
  const prevView = useRef(`${focus}/${resets}`);
  const overview = useMemo(() => {
    const [cx, cy, cz] = bounds.center;
    const sy = bounds.size[1];
    return {
      pos: new THREE.Vector3(...narrow),
      look: new THREE.Vector3(cx, cy - sy * 0.08, cz),
    };
  }, [bounds, ...narrow]);
  useEffect(() => {
    if (!moved.current && focus === 'overview') camera.position.copy(overview.pos);
  }, [overview]);
  const close = useMemo(() => {
    const [tx, ty, tz] = thermoPos;
    return {
      pos: new THREE.Vector3(tx + 2.1, ty + 0.2, tz), // in the room, so no roof or wall is in between
      look: new THREE.Vector3(tx, ty, tz),
    };
  }, [thermoPos]);

  useEffect(() => {
    const view = `${focus}/${resets}`;
    if (prevView.current !== view) {
      animating.current = true;
      moved.current = false;
      prevView.current = view;
    }
  }, [focus, resets]);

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
      target={[tcx, tcy - bounds.size[1] * 0.08, tcz]}
      enablePan
      autoRotate={spin && focus === 'overview'}
      autoRotateSpeed={1.2}
      maxPolarAngle={Math.PI * 0.48}
      minDistance={2}
      maxDistance={60}
      onStart={() => {
        animating.current = false;
        moved.current = true;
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
  controls,
  resets,
  pins,
  spin = false,
  theme = 'dark',
}: {
  geometry: GeometryJson;
  ep: EpResults | null;
  signals: TwinSignals;
  unit: UnitMode;
  focus: Focus;
  onBackgroundClick: () => void;
  onThermostatClick: () => void;
  epOverlay: boolean;
  controls: ThermostatControls;
  /** Callouts around the house. Left out: the set of the BOPTEST page. */
  pins?: PinSpec[];
  spin?: boolean;
  theme?: ThemeMode;
  /** Counts presses of Overview, so that it also works after orbiting in the overview. */
  resets: number;
}) {
  // One fixed parent for all labels. Without it drei moves them when its event target connects, and one can end up empty.
  const overlay = useRef<HTMLDivElement>(null!);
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

  const floorInsideC =
    floor && ep?.surfTemps
      ? epValue(ep.surfTemps, ep.surfIndex.get(normName(floor.surface.name)) ?? -1, epHour, ep.meta.hours)
      : null;
  const insideSouthC =
    south && ep?.surfTemps
      ? epValue(ep.surfTemps, ep.surfIndex.get(normName(south.surface.name)) ?? -1, epHour, ep.meta.hours)
      : signals.zoneC;
  const thermoPos = useMemo<[number, number, number]>(() => [cx - sx / 2 + 0.05, bounds.minY + 1.5, cz], [bounds, cx, cz, sx]);
  const gridSize = Math.max(sx, sz) * 1.6;
  const gridCell = useMemo(() => cssVar('--grid-cell', '#2a3544'), [theme]);
  const gridSection = useMemo(() => cssVar('--grid-section', '#3d4a5c'), [theme]);
  const places = useMemo(() => {
    const ids: PinId[] = ['south', 'north', 'floor', 'zone', 'outdoor', 'real'];
    const out = Object.fromEntries(ids.map((id) => [id, placePin(id, bounds)])) as Record<PinId, PinPlace>;
    out.real.anchor = thermoPos;
    return out;
  }, [bounds, thermoPos]);
  const shownPins: PinSpec[] = pins ?? [
    { id: 'south', label: 'Inside Wall', valueC: insideSouthC },
    { id: 'north', label: 'Outside Wall', valueC: null, note: 'outside face not in EP export' },
    { id: 'floor', label: 'Floor', valueC: floorInsideC, note: floorInsideC !== null ? 'inside face' : undefined },
    { id: 'outdoor', label: 'Outdoor Air', valueC: signals.outdoorC },
    { id: 'zone', label: 'Zone Air', valueC: signals.zoneC },
  ];

  const overviewCam = useMemo(() => overviewCamera(bounds, 2), [bounds]); // the rig corrects it for the window

  return (
    <div ref={overlay} style={{ position: 'relative', width: '100%', height: '100%', overflow: 'hidden' }}>
    <Canvas
      camera={{ position: overviewCam, fov: 45, near: 0.1, far: 200 }}
      gl={{ antialias: true, alpha: false }}
      onPointerMissed={() => onBackgroundClick()}
      style={{ width: '100%', height: '100%' }}
    >
      <color attach="background" args={[getComputedStyle(document.documentElement).getPropertyValue('--scene-bg').trim() || '#0f1419']} />
      <ambientLight intensity={0.5} />
      <directionalLight position={[cx - 6, cy + sy + 6, cz + 8]} intensity={1.15} castShadow />
      <Grid
        position={[cx, bounds.minY - 0.02, cz]}
        args={[gridSize, gridSize]}
        cellSize={1}
        cellThickness={0.45}
        sectionSize={5}
        sectionThickness={0.9}
        fadeDistance={gridSize * 1.2}
        infiniteGrid={false}
        cellColor={gridCell}
        sectionColor={gridSection}
      />
      <Shell meshes={meshes} signals={signals} ep={ep} epHour={epHour} focus={focus} />
      <Thermostat position={thermoPos} signals={signals} unit={unit} focused={focus === 'thermostat'} controls={controls} portal={overlay} onOpen={onThermostatClick} />
      {focus === 'overview' &&
        shownPins.map(({ id, ...pin }) => {
          const { anchor, tip } = places[id];
          return <Bubble key={id} portal={overlay} center={bounds.center} anchor={anchor} tip={tip} unit={unit} {...pin} free={id === 'outdoor'} muted={pin.muted ?? pin.valueC === null} />;
        })}
      <CameraRig spin={spin} focus={focus} resets={resets} bounds={bounds} thermoPos={thermoPos} />
    </Canvas>
    </div>
  );
}