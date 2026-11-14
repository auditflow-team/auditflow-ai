// 🔔 화면 알림 목록 (담당: 유수환). 2026-11-06 결정: 🔔 목록만 (팝업 없음), 2026-11-14부터 사이드바 프로필 아래. 15초마다 다시 읽습니다.
// 읽음 표시는 이 브라우저의 편의 기능이라 localStorage에 둡니다 (사람마다 따로, 없어도 동작).
import { useEffect, useMemo, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Bell } from "lucide-react";
import { MOCK_SESSION } from "@/mocks";
import { DEMO_ACTORS, useCurrentActorOption } from "@/app/actor";
import { ROLE_LABEL } from "@/app/RoleSwitcher";
import { cn } from "@/shared/lib/utils";
import { listItemPeople, listNotificationEvents } from "./api";
import { notificationsFor } from "./rules";
import { usePeople } from "@/features/action-items/people";

const SEEN_KEY = (actorKey: string) => `auditflow.seenNotifications.${actorKey}`;

function loadSeen(key: string): string[] {
  try {
    return JSON.parse(window.localStorage.getItem(key) ?? "[]") as string[];
  } catch {
    return [];
  }
}

function saveSeen(key: string, ids: string[]) {
  try {
    window.localStorage.setItem(key, JSON.stringify(ids));
  } catch {
    // 저장 못 해도 이번 화면에서는 읽음으로 보임
  }
}

// "val-1 · ASSIGNEE" → "김도윤 · 담당자" (시연 인원에 없으면 ID 그대로, 스케줄러는 "시스템")
function whoLabel(detail: string): string {
  const [id, role] = detail.split(" · ");
  if (id === "system") return "시스템";
  const name = DEMO_ACTORS.find((o) => o.actor.actor_id === id)?.name ?? id;
  return `${name} · ${ROLE_LABEL[role] ?? role}`;
}

const timeOf = (iso: string) => new Date(iso).toLocaleTimeString("ko-KR", { hour: "2-digit", minute: "2-digit", hour12: false });

export function NotificationBell() {
  const current = useCurrentActorOption();
  const session = MOCK_SESSION.audit_session_id;
  const events = useQuery({ queryKey: ["notification-events", session], queryFn: () => listNotificationEvents(session), refetchInterval: 15_000 });
  const items = useQuery({ queryKey: ["notification-items", session], queryFn: () => listItemPeople(session), refetchInterval: 15_000 });
  const people = usePeople();
  const names = useMemo(() => new Map((people.data ?? []).map((p) => [p.person_id, p.name])), [people.data]);
  const list = notificationsFor(events.data ?? [], current.actor, items.data ?? [], names);

  const seenKey = SEEN_KEY(current.key);
  const [seen, setSeen] = useState<string[]>(() => loadSeen(seenKey));
  useEffect(() => setSeen(loadSeen(seenKey)), [seenKey]);
  const unread = list.filter((n) => !seen.includes(n.id)).length;

  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const close = (e: MouseEvent) => {
      if (box.current && !box.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
  }, [open]);

  const markAllRead = () => {
    const ids = list.map((n) => n.id);
    setSeen(ids);
    saveSeen(seenKey, ids);
  };

  return (
    <div className="relative" ref={box}>
      <button
        type="button"
        aria-label={`알림 ${unread}건`}
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
        className="flex h-8 items-center gap-1.5 rounded-full border border-white/25 bg-white/10 px-3 text-xs text-white hover:bg-white/15"
      >
        <Bell className="size-4" aria-hidden />
        알림
        <span
          className={cn(
            "flex h-[18px] min-w-[18px] items-center justify-center rounded-full px-1.5 text-[10px] font-bold",
            unread ? "bg-amber text-white" : "bg-white/15 text-white/70",
          )}
        >
          {unread}
        </span>
      </button>
      {open && (
        // 사이드바(남색) 안에서 열리므로 글자색을 따로 지정하고, 오른쪽 본문 쪽으로 펼침
        <div role="dialog" aria-label="알림 목록" className="absolute left-0 z-20 mt-2 w-80 rounded-lg border border-line bg-surface text-ink shadow-lg">
          <div className="flex items-center justify-between border-b border-line px-3 py-2 text-sm">
            <span className="font-semibold text-navy">알림 · {current.name}</span>
            <button type="button" onClick={markAllRead} className="text-xs text-muted hover:text-ink">
              모두 읽음
            </button>
          </div>
          {events.isLoading || items.isLoading ? (
            <p className="px-3 py-4 text-sm text-muted">불러오는 중…</p>
          ) : events.error || items.error ? (
            <p className="px-3 py-4 text-sm text-bad">알림을 불러오지 못했습니다. 잠시 뒤 다시 시도합니다.</p>
          ) : list.length === 0 ? (
            <p className="px-3 py-4 text-sm text-muted">지금 역할로 받을 알림이 없습니다.</p>
          ) : (
            <ul className="max-h-80 overflow-auto">
              {list.map((n) => (
                <li key={n.id} className={cn("border-b border-line px-3 py-2 last:border-0", !seen.includes(n.id) && "bg-amber-soft/40")}>
                  <div className="text-sm">{n.title}</div>
                  <div className="text-[11px] text-muted">
                    {timeOf(n.occurred_at)} · {whoLabel(n.detail)}
                  </div>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </div>
  );
}
