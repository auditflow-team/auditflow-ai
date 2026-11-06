// Run: npx vitest run --config vitest.search.config.ts
// Test tools: npm install --no-save --package-lock=false vitest@2.1.9 jsdom@25 @testing-library/react@16
import path from "node:path";
import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  resolve: { alias: { "@": path.resolve(__dirname, "src") } },
  test: { environment: "jsdom", include: ["src/features/search/*.test.tsx"] },
});
