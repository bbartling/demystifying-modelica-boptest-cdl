import { describe, expect, it } from 'vitest';
import * as THREE from 'three';
import { insideShift, nearness, overviewCamera, placePin, type PinId } from './pins';
import type { HouseBounds } from './geometry';

const house: HouseBounds = { center: [5, 2.5, 4], size: [10, 5, 8], minY: 0, maxY: 5 };
const side: PinId[] = ['south', 'north', 'floor', 'real'];
const all: PinId[] = [...side, 'zone', 'outdoor'];

describe('overview in a narrow window', () => {
  it('keeps the end of every pin inside of the window, from a wide screen to a phone', () => {
    for (const aspect of [2, 1.3, 1, 0.66, 0.5]) {
      const camera = new THREE.PerspectiveCamera(45, aspect, 0.1, 200);
      camera.position.set(...overviewCamera(house, aspect));
      camera.lookAt(5, 2.1, 4);
      camera.updateMatrixWorld();
      for (const id of all) {
        const at = new THREE.Vector3(...placePin(id, house).tip).project(camera);
        expect(Math.abs(at.x), `${id} at ${aspect}`).toBeLessThan(1);
        expect(Math.abs(at.y), `${id} at ${aspect}`).toBeLessThan(1);
      }
    }
  });

  it('moves a label into the window, and lets it go with a pin that is not in it', () => {
    expect(insideShift(200, 50, 390)).toBe(0);
    expect(insideShift(10, 50, 390)).toBe(44);
    expect(insideShift(380, 50, 390)).toBe(-44);
    expect(insideShift(-5, 50, 390)).toBe(0);
    expect(insideShift(10, 300, 390)).toBe(0);
  });
});

describe('callout pins', () => {
  it('puts every side pin on one ring outside the house', () => {
    const r = [...side, 'outdoor' as const].map((id) => {
      const { tip } = placePin(id, house);
      return Math.hypot(tip[0] - 5, tip[2] - 4);
    });
    r.forEach((x) => expect(x).toBeCloseTo(r[0], 6));
    expect(r[0]).toBeGreaterThan(Math.hypot(5, 4));
  });

  it('keeps leaders outside the house and apart from each other', () => {
    for (const id of side) {
      const { anchor, tip } = placePin(id, house);
      for (let t = 0.02; t <= 1; t += 0.02) {
        const x = anchor[0] + t * (tip[0] - anchor[0]);
        const z = anchor[2] + t * (tip[2] - anchor[2]);
        expect(x > 0 && x < 10 && z > 0 && z < 8, `${id} at ${t}`).toBe(false);
      }
    }
    const cross = (a: number[], b: number[], c: number[]) => (b[0] - a[0]) * (c[2] - a[2]) - (b[2] - a[2]) * (c[0] - a[0]);
    for (const a of side) for (const b of side) {
      if (a >= b) continue;
      const p = placePin(a, house);
      const q = placePin(b, house);
      const hit = cross(p.anchor, p.tip, q.anchor) * cross(p.anchor, p.tip, q.tip) < 0 && cross(q.anchor, q.tip, p.anchor) * cross(q.anchor, q.tip, p.tip) < 0;
      expect(hit, `${a} crosses ${b}`).toBe(false);
    }
  });

  it('fades a pin as it goes behind the house and back', () => {
    const { tip } = placePin('real', house); // west
    const seen = [0, 90, 180].map((deg) => nearness(tip, house.center, [5 + 20 * Math.cos((deg * Math.PI) / 180), 8, 4 + 20 * Math.sin((deg * Math.PI) / 180)]));
    expect(seen[0]).toBe(0);
    expect(seen[1]).toBeGreaterThan(seen[0]);
    expect(seen[2]).toBe(1);
    expect(nearness(placePin('zone', house).tip, house.center, [-15, 8, 4])).toBe(1);
    all.forEach((id) => placePin(id, house).tip.forEach((x) => expect(Number.isFinite(x)).toBe(true)));
  });
});
