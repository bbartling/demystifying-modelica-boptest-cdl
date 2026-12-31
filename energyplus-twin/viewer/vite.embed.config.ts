import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

/** ES library build for `createHouseViewer` (agents and host pages). */
export default defineConfig({
  plugins: [react()],
  // The library runs in a plain page, which has no `process`.
  define: { 'process.env.NODE_ENV': '"production"', __TWIN_READ_ONLY__: 'false' },
  build: {
    emptyOutDir: false,
    outDir: 'dist/embed',
    lib: {
      entry: 'src/embed/house-viewer.ts',
      name: 'TwinHouseViewer',
      formats: ['es'],
      fileName: 'house-viewer',
    },
    rollupOptions: {
      external: [],
    },
    target: 'es2022',
  },
});