import * as THREE from 'three';
import type { SurfaceJson } from './geometry';

/** Default face colours by surface type when no live temperatures are shown (common BIM defaults). */
export function surfaceTypeColor(surface: SurfaceJson): { color: THREE.Color; opacity: number } {
  const outdoors = surface.boundary === 'Outdoors';
  const type = surface.type || 'Wall';
  let hex = '#c8bfb0';
  let opacity = 0.92;
  switch (type) {
    case 'Wall':
      hex = outdoors ? '#d4c4a8' : '#ebe4d8';
      opacity = 0.93;
      break;
    case 'Roof':
      hex = '#6a6258';
      opacity = 0.9;
      break;
    case 'Ceiling':
      hex = '#f2efe8';
      opacity = 0.88;
      break;
    case 'Floor':
      hex = '#a39e96';
      opacity = 0.9;
      break;
    case 'Window':
      hex = '#7ec0f0';
      opacity = 0.5;
      break;
    case 'Door':
      hex = '#9a7b4f';
      opacity = 0.9;
      break;
    default:
      hex = outdoors ? '#bfb6a8' : '#d8d2c8';
  }
  return { color: new THREE.Color(hex), opacity };
}