// 공통 레이아웃 (담당: 유수환). 로그인 화면 없음 (contracts §0-2)
import { NavLink, Outlet } from "react-router-dom";
import { Archive, CalendarClock, ClipboardList, LayoutDashboard, MessagesSquare } from "lucide-react";
import { MOCK_SESSION } from "@/mocks";
import { RoomStatusBar } from "@/features/room-status/RoomStatusBar";
import { cn } from "@/shared/lib/utils";
import { SimulationBanner } from "./SimulationBanner";
import { RoleSwitcher } from "./RoleSwitcher";
import { NotificationBell } from "@/features/notifications/NotificationBell";

const NAV = [
  { to: "/front-room", label: "Front Room", icon: MessagesSquare },
  { to: "/command-center", label: "Command Center", icon: LayoutDashboard },
  { to: "/back-room", label: "Back Room", icon: ClipboardList },
  { to: "/schedule", label: "Ready & Schedule", icon: CalendarClock },
  { to: "/post-audit", label: "Post-Audit", icon: Archive },
];

export function AppLayout() {
  return (
    <div className="flex h-screen flex-col">
      <SimulationBanner />
      <div className="flex min-h-0 flex-1">
        <aside className="flex w-56 shrink-0 flex-col border-r border-line bg-surface">
          <div className="px-5 py-5">
            <div className="text-lg font-bold tracking-tight text-navy">AuditFlow AI</div>
            <div className="text-xs text-muted">감사합니다</div>
          </div>
          <nav className="flex flex-col gap-1 px-3">
            {NAV.map(({ to, label, icon: Icon }) => (
              <NavLink
                key={to}
                to={to}
                className={({ isActive }: { isActive: boolean }) =>
                  cn("flex items-center gap-2.5 rounded-lg px-3 py-2 text-sm", isActive ? "bg-navy text-white" : "text-ink hover:bg-canvas")
                }
              >
                <Icon className="size-4" />
                {label}
              </NavLink>
            ))}
          </nav>
          <div className="mt-auto border-t border-line px-5 py-4 text-xs">
            <div className="font-semibold">{MOCK_SESSION.name} <span className="text-amber">MOCK</span></div>
            <div className="text-muted">Day {MOCK_SESSION.day} · {MOCK_SESSION.now}</div>
          </div>
        </aside>
        <div className="flex min-w-0 flex-1 flex-col">
          <header className="flex items-center justify-end gap-3 border-b border-line bg-surface px-6 py-2">
            <NotificationBell />
            <RoleSwitcher />
          </header>
          <main className="min-h-0 flex-1 overflow-auto p-6">
            <Outlet />
          </main>
          <RoomStatusBar />
        </div>
      </div>
    </div>
  );
}
