import { Navigate, Route, Routes } from "react-router-dom";
import { lazy, Suspense } from "react";
import { AppLayout } from "./AppLayout";
import { FrontRoomPage } from "@/pages/FrontRoomPage";
import { CommandCenterPage } from "@/pages/CommandCenterPage";
import { BackRoomPage } from "@/pages/BackRoomPage";
import { ReadySchedulePage } from "@/pages/ReadySchedulePage";
import { PostAuditPage } from "@/pages/PostAuditPage";

const QwenSummaryDemo = import.meta.env.DEV && import.meta.env.VITE_QWEN_PREVIEW === 'true'
  ? lazy(() => import('@/features/search/QwenSummaryDemo')) : null;

export function App() {
  if (QwenSummaryDemo
    && ['127.0.0.1', 'localhost', '[::1]'].includes(window.location.hostname)
    && window.location.pathname === '/qwen-preview') {
    return <Suspense fallback={<p>데모 불러오는 중…</p>}><QwenSummaryDemo /></Suspense>;
  }
  return (
    <Routes>
      <Route element={<AppLayout />}>
        <Route index element={<Navigate to="/front-room" replace />} />
        <Route path="/front-room" element={<FrontRoomPage />} />
        <Route path="/command-center" element={<CommandCenterPage />} />
        <Route path="/back-room" element={<BackRoomPage />} />
        <Route path="/schedule" element={<ReadySchedulePage />} />
        <Route path="/post-audit" element={<PostAuditPage />} />
      </Route>
    </Routes>
  );
}
