/** Copy Lesson 5 StreamingAssets into public/ before build (geometry + optional EP hourly bins). */
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const defaultSrc = path.resolve(here, '../../../demystifying-modelica-boptest-cdl/labs/tutorial05/webgl/StreamingAssets');
const src = process.env.STREAMING_ASSETS_SRC || defaultSrc;
const dest = path.resolve(here, '../public/streaming');

if (!fs.existsSync(src)) {
  console.error('Missing StreamingAssets at', src);
  process.exit(1);
}
fs.mkdirSync(dest, { recursive: true });
for (const name of fs.readdirSync(src)) {
  fs.copyFileSync(path.join(src, name), path.join(dest, name));
}
console.log('Copied StreamingAssets -> public/streaming');