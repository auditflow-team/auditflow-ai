import { defineConfig } from "vitest/config";
import config from "./vitest.search.config";

// Explicit opt-in: needs an isolated, seeded FastAPI + real search runtime.
export default defineConfig({
  ...config,
  test: { ...config.test, include: ["src/features/search/*.live.tsx"], testTimeout: 120_000, hookTimeout: 120_000 },
});
