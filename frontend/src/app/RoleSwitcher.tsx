// [MOCK] 시연용 역할 전환 선택기 (담당: 유수환). 로그인 기능이 아닙니다 (contracts §1 "역할 전환 UI와 actor 전달 방식").
// 2026-11-06 화면 결정(D2): 상단 오른쪽 칩 = "이름 · 역할 · 부서". 직급 칸은 인원 등록표에 없어 표시하지 않습니다.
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

export function RoleSwitcher() {
  const current = useCurrentActorOption();
  const { actor } = current;
  return (
    <div className="flex items-center gap-2 text-sm">
      <a
        href={USE_MOCK ? "?api=real" : "?api=mock"}
        title={USE_MOCK ? "실제 API로 바꾸기 (백엔드가 떠 있어야 함)" : "MOCK 데이터로 바꾸기"}
        className={USE_MOCK ? "rounded bg-canvas px-1.5 py-0.5 text-xs text-muted" : "rounded bg-ok-soft px-1.5 py-0.5 text-xs text-ok"}
      >
        {USE_MOCK ? "MOCK 데이터" : "실제 API"} · 바꾸기
      </a>
      <span className="rounded bg-amber-soft px-1.5 py-0.5 text-xs text-amber">시연용 역할 전환 — 실제 로그인 아님</span>
      <div className="flex items-center gap-2 rounded-full border border-line bg-surface py-0.5 pl-1 pr-2">
        <span aria-hidden className="flex size-6 items-center justify-center rounded-full bg-navy-soft text-xs font-bold text-navy">
          {current.name.slice(0, 1)}
        </span>
        <label htmlFor="demo-actor" className="sr-only">
          지금 행동하는 사람
        </label>
        <select
          id="demo-actor"
          value={current.key}
          onChange={(e) => setCurrentActor(e.target.value)}
          title={current.does}
          className="max-w-64 bg-transparent py-1 text-sm font-medium outline-none"
        >
          {DEMO_ACTORS.map((o) => (
            <option key={o.key} value={o.key}>
              {o.name} · {ROLE_LABEL[o.actor.role] ?? o.actor.role} · {o.actor.department_code ?? "—"} — {o.does}
            </option>
          ))}
        </select>
        <span className="sr-only">
          {actor.actor_id} {actor.role}
        </span>
      </div>
    </div>
  );
}
