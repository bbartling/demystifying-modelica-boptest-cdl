import react from '@vitejs/plugin-react';
import { defineConfig } from 'vite';

/** The office and the site app, served by simple/serve.py. */
export default defineConfig({
  root: 'simple',
  base: './',
  plugins: [react()],
  define: { __TWIN_READ_ONLY__: 'true' }, // the settings of the older page are not read here
  build: { rollupOptions: { input: ['simple/index.html', 'simple/office.html'] }, outDir: '../dist-simple', emptyOutDir: true, chunkSizeWarningLimit: 1500 },
  server: { proxy: { '/data': 'http://127.0.0.1:5200' } },
});
