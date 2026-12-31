import { defineConfig } from 'vitest/config';

export default defineConfig({
  define: { __TWIN_READ_ONLY__: 'false' },
  test: {
    environment: 'node',
    include: ['src/**/*.test.ts', 'simple/src/**/*.test.ts'],
  },
});