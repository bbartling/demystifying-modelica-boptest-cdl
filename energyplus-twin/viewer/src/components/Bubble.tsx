import { useMemo, useRef } from 'react';
import { useFrame } from '@react-three/fiber';
import { Html } from '@react-three/drei';
import * as THREE from 'three';
import type { UnitMode } from '../lib/units';
import { formatTemp } from '../lib/units';
import { insideShift, nearness, type Vec3 } from '../lib/pins';
import { cssVar } from '../lib/themeVars';

type Props = {
  portal: React.RefObject<HTMLElement>;
  anchor: Vec3;
  tip: Vec3;
  center: Vec3;
  label: string;
  valueC: number | null;
  unit: UnitMode;
  source?: 'sim' | 'real';
  muted?: boolean;
  /** Stands free above the house, so it never fades. */
  free?: boolean;
  note?: string;
};

const FULL_SIZE_M = 20; // at this camera distance a label has its normal size
/**
 * A pin that belongs to the house: leader, both ends and label are placed in the 3D scene, so they orbit with it.
 * The label turns to the camera, shrinks with distance and fades, with its leader, behind the house.
 */
export function Bubble({ portal, anchor, tip, center, label, valueC, unit, source = 'sim', muted, free, note }: Props) {
  const color = source === 'real' ? cssVar('--real', '#ffb020') : cssVar('--sim', '#6db3ff');
  const box = useRef<HTMLDivElement>(null);
  const parts = useRef<THREE.Group>(null);
  const middle = useMemo<Vec3>(() => [(anchor[0] + tip[0]) / 2, (anchor[1] + tip[1]) / 2, (anchor[2] + tip[2]) / 2], [anchor, tip]);
  const { length, turn } = useMemo(() => {
    const along = new THREE.Vector3(tip[0] - anchor[0], tip[1] - anchor[1], tip[2] - anchor[2]);
    const length = along.length();
    return { length, turn: new THREE.Quaternion().setFromUnitVectors(new THREE.Vector3(0, 1, 0), along.normalize()) };
  }, [anchor, tip]);
  const at = useMemo(() => new THREE.Vector3(...tip), [tip]);

  useFrame(({ camera, size: view }) => {
    const near = free ? 1 : nearness(tip, center, [camera.position.x, camera.position.y, camera.position.z]);
    const size = Math.min(1.1, Math.max(0.7, FULL_SIZE_M / camera.position.distanceTo(at)));
    if (box.current) {
      box.current.style.opacity = (0.45 + 0.55 * near).toFixed(3);
      const x = ((at.clone().project(camera).x + 1) / 2) * view.width;
      box.current.style.transform = `translateX(${insideShift(x, (box.current.offsetWidth * size) / 2, view.width).toFixed(1)}px) scale(${size.toFixed(3)})`;
    }
    parts.current?.traverse((o) => {
      const m = (o as THREE.Mesh).material as THREE.MeshBasicMaterial | undefined;
      if (m) m.opacity = 0.12 + 0.78 * near;
    });
  });

  return (
    <group>
      <group ref={parts}>
        <mesh position={middle} quaternion={turn}>
          <cylinderGeometry args={[0.022, 0.022, length, 6]} />
          <meshBasicMaterial color={color} transparent depthWrite={false} />
        </mesh>
        {[anchor, tip].map((p, i) => (
          <mesh key={i} position={p}>
            <sphereGeometry args={[i ? 0.07 : 0.11, 16, 12]} />
            <meshBasicMaterial color={color} transparent depthWrite={false} />
          </mesh>
        ))}
      </group>
      <Html portal={portal} position={tip} center zIndexRange={[10, 0]} style={{ pointerEvents: 'none' }}>
        <div ref={box} className={`pin pin-${source}`} data-muted={muted || undefined} data-testid={`pin-${label.toLowerCase().replace(/\W+/g, '-')}`}>
          <span>{label}</span> <strong>{formatTemp(valueC, unit)}</strong>
          {note ? <small>{note}</small> : null}
        </div>
      </Html>
    </group>
  );
}
