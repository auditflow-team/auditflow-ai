import { Navigate, Route, Routes } from "react-router-dom";
import { AppLayout } from "./AppLayout";
import { FrontRoomPage } from "@/pages/FrontRoomPage";
import { CommandCenterPage } from "@/pages/CommandCenterPage";
import { BackRoomPage } from "@/pages/BackRoomPage";
import { ReadySchedulePage } from "@/pages/ReadySchedulePage";
import { PostAuditPage } from "@/pages/PostAuditPage";

export function App() {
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
