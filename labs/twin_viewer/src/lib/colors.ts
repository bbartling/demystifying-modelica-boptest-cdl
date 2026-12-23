import * as THREE from 'three';

/** Blue → green → red ramp, meters in °C. */
export function tempColorC(c: number, min = -5, max = 30): THREE.Color {
  const t = Math.max(0, Math.min(1, (c - min) / (max - min)));
  const col = new THREE.Color();
  if (t < 0.5) col.setRGB(0.15 + t * 0.2, 0.35 + t * 0.9, 0.95 - t * 0.4);
  else {
    const u = (t - 0.5) * 2;
    col.setRGB(0.25 + u * 0.85, 0.85 - u * 0.55, 0.35 - u * 0.2);
  }
  return col;
}

export function rampStops(min: number, max: number): { pct: number; c: string }[] {
  const steps = 9;
  return Array.from({ length: steps }, (_, i) => {
    const t = i / (steps - 1);
    const temp = min + t * (max - min);
    const col = tempColorC(temp, min, max);
    return { pct: t * 100, c: `#${col.getHexString()}` };
  });
}