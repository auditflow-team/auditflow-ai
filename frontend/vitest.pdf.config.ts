// npm install --no-package-lock (lockfile ownership is coordinated separately)
// npm test
import path from "node:path";
import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  resolve: { alias: { "@": path.resolve(__dirname, "src") } },
  test: { environment: "jsdom", include: ["src/**/*.test.tsx"] },
});
