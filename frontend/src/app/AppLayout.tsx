// 공통 레이아웃 (담당: 유수환). 로그인 화면 없음 (contracts §0-2)
import { useEffect, useRef } from "react";
import { NavLink, Outlet, useLocation } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import { Archive, CalendarClock, ClipboardList, LayoutDashboard, MessagesSquare } from "lucide-react";
import { MOCK_SESSION, USE_MOCK } from "@/mocks";
import { useNow } from "@/features/action-items/useNow";
import { RoomStatusBar } from "@/features/room-status/RoomStatusBar";
import { cn } from "@/shared/lib/utils";
import { SimulationBanner } from "./SimulationBanner";
import { ApiModeToggle, DemoNotice, RoleSwitcher } from "./RoleSwitcher";
import { useCurrentActorOption } from "./actor";
import { NotificationBell } from "@/features/notifications/NotificationBell";

const NAV = [
  { to: "/command-center", label: "Command Center", icon: LayoutDashboard }, // 맨 위 (2026-11-11 유수환 결정)
  { to: "/front-room", label: "Front Room", icon: MessagesSquare },
  { to: "/back-room", label: "Back Room", icon: ClipboardList },
  { to: "/schedule", label: "Ready & Schedule", icon: CalendarClock },
  { to: "/post-audit", label: "Post-Audit", icon: Archive },
];

/**
 * 시연용 역할 전환 = 다른 사람이 로그인한 것과 같게 다룹니다.
 * 이전 사람으로 받은 조회 결과(캐시)를 버리고 새 요청 주체로 다시 받고, 화면의 선택·후보·입력 상태도 처음부터 그립니다.
 */
function useResetOnActorChange(): string {
  const { key } = useCurrentActorOption();
  const queryClient = useQueryClient();
  const prev = useRef(key);
  useEffect(() => {
    if (prev.current === key) return;
    prev.current = key;
    void queryClient.cancelQueries();
    void queryClient.resetQueries(); // 보이는 화면의 조회는 새 헤더로 다시 받음
  }, [key, queryClient]);
  return key;
}

const KST_TIME = new Intl.DateTimeFormat("ko-KR", { timeZone: "Asia/Seoul", hour: "2-digit", minute: "2-digit", hour12: false });

/** 좌측 아래 세션 표시. MOCK은 시연 대본 시각, 실제 API는 지금 한국 시각 (고정 값을 실제처럼 보이지 않게) */
function SessionInfo() {
  const now = useNow();
  return (
    <>
      <div className="font-semibold">
        {MOCK_SESSION.name} <span className={USE_MOCK ? "text-amber-light" : "text-ok-light"}>{USE_MOCK ? "MOCK" : "실제 API"}</span>
      </div>
      <div className="text-white/60">{USE_MOCK ? `Day ${MOCK_SESSION.day} · ${MOCK_SESSION.now} (시연 시각)` : `지금 ${KST_TIME.format(now)} (한국 시각)`}</div>
    </>
  );
}

/** 공통 하단 Room 현황 줄을 숨길 화면 — Command Center는 같은 내용을 사무실 현황(그림)으로 보여 줘 중복 (2026-11-11 유수환 결정) */
const HIDE_ROOM_BAR = ["/command-center"];

/** Front Room 감사 대기(문서 제시) 탭도 숨김 — PDF를 크게 보이게 (2026-11-13 화면 피드백). 탭은 주소 ?tab=present */
export function hideRoomBar(pathname: string, search: string): boolean {
  if (HIDE_ROOM_BAR.some((p) => pathname.startsWith(p))) return true;
  return pathname.startsWith("/front-room") && new URLSearchParams(search).get("tab") === "present";
}

export function AppLayout() {
  const actorKey = useResetOnActorChange();
  const { pathname, search } = useLocation();
  return (
    <div className="flex h-screen flex-col">
      <div className="flex min-h-0 flex-1">
        {/* 2026-11-14 화면 결정: 남색 사이드바 — 위 프로필(역할 전환)·🔔, 가운데 메뉴, 아래 API 전환·시연 표시·세션·SIMULATION 표시. 상단 바·빨간 띠는 없앰 */}
        <aside className="flex w-60 shrink-0 flex-col bg-navy text-white">
          <div className="flex flex-col items-center gap-3 px-4 pt-7 pb-4">
            <RoleSwitcher />
            <NotificationBell />
          </div>
          <div className="mx-5 mb-3 border-t border-white/15" />
          <nav className="flex flex-col gap-1 px-3">
            {NAV.map(({ to, label, icon: Icon }) => (
              <NavLink
                key={to}
                to={to}
                className={({ isActive }: { isActive: boolean }) =>
                  cn(
                    "flex items-center gap-2.5 rounded-lg px-3 py-2 text-sm",
                    isActive ? "bg-white font-semibold text-navy" : "text-white/75 hover:bg-white/10 hover:text-white",
                  )
                }
              >
                <Icon className="size-4" />
                {label}
              </NavLink>
            ))}
          </nav>
          <div className="mt-auto flex flex-col items-start gap-2 border-t border-white/15 px-5 py-4 text-xs">
            <ApiModeToggle />
            <DemoNotice />
            <div className="mt-1">
              <SessionInfo />
            </div>
            <SimulationBanner />
          </div>
        </aside>
        <div className="flex min-w-0 flex-1 flex-col">
          {/* key: 역할을 바꾸면 페이지를 새로 그려 이전 사람의 선택·후보·증빙 상태가 남지 않게 */}
          <main key={actorKey} className="min-h-0 flex-1 overflow-auto p-6">
            <Outlet />
          </main>
          {!hideRoomBar(pathname, search) && <RoomStatusBar />}
        </div>
      </div>
    </div>
  );
}
