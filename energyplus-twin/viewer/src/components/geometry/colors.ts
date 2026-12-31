import type { Category } from '../../lib/geometryModel';
import { surfaceTypeColor } from '../../lib/surfaceColors';

const LIKE: Record<Exclude<Category, 'shading'>, { type: string; boundary: string }> = {
  wall: { type: 'Wall', boundary: 'Outdoors' }, partition: { type: 'Wall', boundary: 'Surface' }, roof: { type: 'Roof', boundary: 'Outdoors' },
  ceiling: { type: 'Ceiling', boundary: 'Surface' }, floor: { type: 'Floor', boundary: 'Surface' }, window: { type: 'Window', boundary: 'Outdoors' },
  door: { type: 'Door', boundary: 'Outdoors' },
};

export const LABELS: Record<Category, string> = {
  wall: 'Outside wall', partition: 'Inside wall', roof: 'Roof', ceiling: 'Ceiling', floor: 'Floor', window: 'Window', door: 'Door', shading: 'Shading',
};

export function colorOf(category: Category): { color: string; opacity: number } {
  if (category === 'shading') return { color: '#7f9a86', opacity: 0.7 };
  const found = surfaceTypeColor({ name: '', host: '', v: [], ...LIKE[category] });
  return { color: `#${found.color.getHexString()}`, opacity: found.opacity };
}
