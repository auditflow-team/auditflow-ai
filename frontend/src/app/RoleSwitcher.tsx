// [MOCK] 시연용 역할 전환 (담당: 유수환). 로그인 기능이 아닙니다 (contracts §1 "역할 전환 UI와 actor 전달 방식").
// 2026-11-14 화면 결정: 왼쪽 사이드바 맨 위 프로필(큰 사진 + 이름 + "역할 · 부서")을 누르면 사람을 고릅니다.
// "실제 로그인 아님" 표시와 MOCK/실제 API 전환은 사이드바 아래(세션 정보 위)에 둡니다. 직급 칸은 인원 등록표에 없어 표시하지 않습니다.
import { USE_MOCK } from "@/mocks";
import { DEMO_ACTORS, setCurrentActor, useCurrentActorOption } from "./actor";

/** 역할 값 → 화면 이름 (UI 자율, 값은 contracts §1) */
export const ROLE_LABEL: Record<string, string> = {
  SCRIBE: "Scribe",
  BACK_ROOM_LEAD: "Back Room Lead",
  ASSIGNEE: "담당자",
  REVIEWER: "책임자",
  QA: "QA",
  SCHEDULER: "일정 담당자",
  QA_HEAD: "QA Head",
  ADMIN: "관리자",
};

/**
 * [임시] 프로필 사진 자리 — 실제 사진을 받기 전까지 Command Center 사무실 현황 캐릭터로 대신합니다.
 * 몸 색은 사무실 현황과 같게: 담당자 초록, 그 외 남색.
 */
function PlaceholderAvatar({ role }: { role: string }) {
  const body = role === "ASSIGNEE" ? "#8BBF5A" : "#3C5A8C";
  return (
    <div className="flex size-32 items-end justify-center overflow-hidden rounded-full border-4 border-white/90 bg-navy-soft ring-6 ring-white/10">
      <svg viewBox="0 0 36 46" width="88" height="112" aria-hidden className="-mb-6 block">
        <rect x="7" y="20" width="22" height="25" rx="9" fill={body} />
        <circle cx="18" cy="11" r="9" fill="#F5C518" />
        <circle cx="15" cy="8" r="2.5" fill="#FFE27A" />
      </svg>
    </div>
  );
}

/** 사이드바 맨 위 프로필. 사진·이름을 누르면 시연 인원 목록이 열립니다 (보이지 않는 선택기를 프로필 위에 겹침) */
export function RoleSwitcher() {
  const current = useCurrentActorOption();
  const { actor } = current;
  return (
    <div className="relative flex flex-col items-center gap-3 rounded-2xl px-2 py-2 focus-within:ring-2 focus-within:ring-white/60 hover:bg-white/5">
      <PlaceholderAvatar role={actor.role} />
      <div className="text-center">
        <div className="text-lg font-bold text-white">{current.name}</div>
        <div className="text-[13px] text-white/70">
          {ROLE_LABEL[actor.role] ?? actor.role} · {actor.department_code ?? "—"}
        </div>
      </div>
      <label htmlFor="demo-actor" className="sr-only">
        지금 행동하는 사람
      </label>
      <select
        id="demo-actor"
        value={current.key}
        onChange={(e) => setCurrentActor(e.target.value)}
        title={`눌러서 시연 인원 바꾸기 — 지금: ${current.does}`}
        className="absolute inset-0 size-full cursor-pointer bg-white text-black opacity-0"
      >
        {/* 2026-11-14 화면 피드백: 펼친 명단은 모두 검은 글씨 (사이드바의 흰 글씨가 목록에 물려 안 보이던 문제) */}
        {DEMO_ACTORS.map((o) => (
          <option key={o.key} value={o.key} className="bg-white text-black">
            {o.name} · {ROLE_LABEL[o.actor.role] ?? o.actor.role} · {o.actor.department_code ?? "—"} — {o.does}
          </option>
        ))}
      </select>
      <span className="sr-only">
        {actor.actor_id} {actor.role}
      </span>
    </div>
  );
}

/** MOCK 데이터 ↔ 실제 API 전환 (주소의 ?api= 값으로 바꿈) */
export function ApiModeToggle() {
  return (
    <a
      href={USE_MOCK ? "?api=real" : "?api=mock"}
      title={USE_MOCK ? "실제 API로 바꾸기 (백엔드가 떠 있어야 함)" : "MOCK 데이터로 바꾸기"}
      className={
        USE_MOCK
          ? "inline-flex rounded-full border border-white/25 bg-white/10 px-2.5 py-1 text-xs text-white/85 hover:bg-white/15"
          : "inline-flex rounded-full border border-ok-light/50 bg-ok-light/15 px-2.5 py-1 text-xs text-ok-light hover:bg-ok-light/25"
      }
    >
      {USE_MOCK ? "MOCK 데이터" : "실제 API"} · 바꾸기
    </a>
  );
}

/** 역할 전환이 로그인이 아님을 알리는 표시 (contracts §1) */
export function DemoNotice() {
  return <span className="inline-flex rounded bg-amber-light/15 px-1.5 py-0.5 text-[11px] text-amber-light">시연용 역할 전환 — 실제 로그인 아님</span>;
}
