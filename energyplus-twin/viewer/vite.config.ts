import react from '@vitejs/plugin-react';
import { defineConfig } from 'vitest/config';

/** Two pages from the same parts: index.html is the EnergyPlus app, edge.html (--mode edge) the one that an edge device serves. */
export default defineConfig(({ mode }) => ({
  plugins: [react()],
  base: './',
  server: { proxy: { '/api': process.env.TWIN ?? 'http://127.0.0.1:5010' } },
  build: { outDir: mode === 'edge' ? 'dist-edge' : 'dist', target: 'es2022', chunkSizeWarningLimit: 1500, rollupOptions: { input: mode === 'edge' ? 'edge.html' : 'index.html' } },
  test: { environment: 'node' },
}));
