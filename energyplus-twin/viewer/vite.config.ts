import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import { createHash } from 'node:crypto';
import { readdirSync, readFileSync, statSync } from 'node:fs';
import path from 'node:path';

/** The same sources give the same name, on every computer: line ends do not count. */
const here = import.meta.dirname;
const SOURCES = ['src', 'public', 'index.html', 'package-lock.json', 'vite.config.ts', '../controller/thermostat_core.js', '../edge/sequence_core.js', '../edge/fake_outputs.js', '../edge/units.js'];
function buildName(): string {
  const files = SOURCES.flatMap((s) => (statSync(path.join(here, s)).isDirectory() ? readdirSync(path.join(here, s), { recursive: true, withFileTypes: true }).filter((f) => f.isFile()).map((f) => path.relative(here, path.join(f.parentPath, f.name))) : [s]));
  const hash = createHash('sha256');
  for (const f of files.map((x) => x.replaceAll('\\', '/')).filter((x) => !x.startsWith('public/streaming/')).sort()) hash.update(`${f}\0`).update(readFileSync(path.join(here, f), 'latin1').replaceAll('\r\n', '\n')).update('\0');
  return hash.digest('hex').slice(0, 12);
}
/** TWIN_READ_ONLY=1: the page of a device that only watches. The code that commands an output is left out, so no setting and no address can bring it back. */
const READ_ONLY = process.env.TWIN_READ_ONLY === '1';
const BUILD = buildName();

export default defineConfig({
  plugins: [react(), { name: 'build-name', generateBundle() { this.emitFile({ type: 'asset', fileName: 'build.json', source: `${JSON.stringify({ build: BUILD, read_only: READ_ONLY })}\n` }); } }],
  define: { __TWIN_BUILD__: JSON.stringify(BUILD), __TWIN_READ_ONLY__: JSON.stringify(READ_ONLY) },
  server: { fs: { allow: ['..'] } },
  base: './',
  build: {
    outDir: READ_ONLY ? 'dist-read-only' : 'dist',
    target: 'es2022',
    assetsInlineLimit: 4096,
    rollupOptions: {
      output: {
        manualChunks(id) {
          if (id.includes('node_modules/three')) return 'three';
          if (id.includes('@react-three')) return 'r3f';
        },
      },
    },
  },
});