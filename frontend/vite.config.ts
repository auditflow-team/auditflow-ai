import path from "node:path";
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  // 환경변수는 저장소 루트의 .env를 사용 (.env.example의 VITE_API_BASE_URL)
  envDir: "..",
  resolve: {
    alias: { "@": path.resolve(__dirname, "./src") },
  },
  server: {
    port: 5173,
    // VITE_API_BASE_URL이 비어 있으면 /api 요청을 로컬 FastAPI(8000)로 넘김
    proxy: { "/api": "http://localhost:8000" },
  },
});
