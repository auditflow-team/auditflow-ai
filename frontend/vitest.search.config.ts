// Run: npx vitest run --config vitest.search.config.ts
// Install locked test dependencies: npm ci
import path from "node:path";
import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  resolve: { alias: { "@": path.resolve(__dirname, "src") } },
  test: { environment: "jsdom", include: ["src/features/search/*.test.tsx"] },
});
