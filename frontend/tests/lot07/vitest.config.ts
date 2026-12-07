import { defineConfig } from 'vitest/config';
export default defineConfig({
  test: { environment: 'node', include: ['tests/lot07/fue0.test.ts'], passWithNoTests: false },
});
