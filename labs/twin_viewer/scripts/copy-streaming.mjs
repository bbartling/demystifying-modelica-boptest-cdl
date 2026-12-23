/** Copy Lesson 5 StreamingAssets into public/ before build (geometry + optional EP hourly bins). */
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const src = path.resolve(here, '../../tutorial05/webgl/StreamingAssets');
const dest = path.resolve(here, '../public/streaming');

if (!fs.existsSync(path.join(src, 'geometry.json'))) {
  console.error('FAIL: missing', path.join(src, 'geometry.json'));
  process.exit(1);
}
fs.rmSync(dest, { recursive: true, force: true });
fs.mkdirSync(dest, { recursive: true });
for (const name of fs.readdirSync(src)) {
  fs.copyFileSync(path.join(src, name), path.join(dest, name));
}
console.log('Copied StreamingAssets -> public/streaming');