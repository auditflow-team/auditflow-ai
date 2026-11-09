// [MOCK] 시연용 역할 전환 (담당: 유수환). 실제 로그인·인증이 아닙니다 — MVP 범위 밖, 향후 고도화 (2026-11-06 팀 합의).
// 고른 사람·역할이 Back Room은 context.actor로, Front Room은 API 헤더(X-Actor-*)로 내려갑니다.
// 서버는 공통 확인 함수(verify_actor)로 등록·활성·역할을 다시 확인하므로, 여기 값은 서버 판단을 대신하지 않습니다.
// 인원은 backend/app/demo_people.py(시드)와 같아야 합니다. 바꿀 때는 두 파일을 함께 바꿉니다.
import { useSyncExternalStore } from "react";
import type { ActorContext } from "@/shared/contracts";

export interface DemoActorOption {
  key: string;
  name: string;
  /** 이 역할로 하는 일 (선택 화면 안내) */
  does: string;
  actor: ActorContext;
}

const opt = (person: string, name: string, role: string, dept: string, does: string): DemoActorOption => ({
  key: `${person}/${role}`,
  name,
  does,
  actor: { actor_id: person, role, department_code: dept },
});

/** 2026-11-06 합의 선택지 (2026-11-09 담당자 변경 시연용으로 val-2·qa-2 추가). 책임자 검토(QA_REVIEW 결정)는 그 건의 reviewer_id(qa-1), 공개 승인·무효화는 QA 역할(head-1, #98), 배정·일정은 승인 권한 없는 lead-1 */
export const DEMO_ACTORS: readonly DemoActorOption[] = [
  opt("scribe-1", "윤재민", "SCRIBE", "QA", "Front Room 감사 요청 접수"),
  opt("val-1", "김도윤", "ASSIGNEE", "VALIDATION", "증빙 선택·제출, 문서 제시"),
  opt("val-2", "정하은", "ASSIGNEE", "VALIDATION", "증빙 선택·제출 (Validation 두 번째 담당자)"),
  opt("qa-2", "박민준", "ASSIGNEE", "QA", "증빙 선택·제출 (QA 담당자)"),
  opt("qa-1", "이서연", "REVIEWER", "QA", "책임자 확인 (승인·반려)"),
  opt("head-1", "최현우", "QA", "QA", "공개 승인·무효화"),
  opt("lead-1", "서지우", "BACK_ROOM_LEAD", "QA", "재배정"),
  opt("lead-1", "서지우", "SCHEDULER", "QA", "일정 배치"),
  opt("head-1", "최현우", "QA_HEAD", "QA", "감사 종료"),
];

const DEFAULT_KEY = "val-1/ASSIGNEE"; // 주 시연 담당자
const STORAGE_KEY = "auditflow.demoActor";

function load(): DemoActorOption {
  let saved: string | null = null;
  try {
    saved = window.localStorage.getItem(STORAGE_KEY);
  } catch {
    // 저장소를 못 쓰는 환경(사생활 보호 모드 등) → 기본값
  }
  return DEMO_ACTORS.find((o) => o.key === saved) ?? DEMO_ACTORS.find((o) => o.key === DEFAULT_KEY)!;
}

let current: DemoActorOption | null = null;
const listeners = new Set<() => void>();

export function getCurrentActorOption(): DemoActorOption {
  return (current ??= load());
}

/** API 함수(React 밖)에서 쓰는 현재 요청 주체 */
export function getCurrentActor(): ActorContext {
  return getCurrentActorOption().actor;
}

export function setCurrentActor(key: string): void {
  const next = DEMO_ACTORS.find((o) => o.key === key);
  if (!next || next.key === current?.key) return;
  current = next;
  try {
    window.localStorage.setItem(STORAGE_KEY, key);
  } catch {
    // 저장 실패해도 이번 화면에서는 바뀐 값을 씀
  }
  listeners.forEach((l) => l());
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

/** 화면에서 쓰는 현재 선택 (바뀌면 다시 그림) */
export function useCurrentActorOption(): DemoActorOption {
  return useSyncExternalStore(subscribe, getCurrentActorOption, getCurrentActorOption);
}

/** [MOCK] 요청 주체 헤더 (서버 get_actor가 읽음, contracts §1·§9) */
export function actorHeaders(actor: ActorContext = getCurrentActor()): Record<string, string> {
  return { "X-Actor-Id": actor.actor_id, "X-Actor-Role": actor.role, ...(actor.department_code ? { "X-Actor-Department": actor.department_code } : {}) };
}

/**
 * JSON 요청 헤더. 공용 apiFetch는 init.headers를 주면 기본 Content-Type이 사라지므로(공용 파일, 수정은 합의 후)
 * 여기서 Content-Type을 함께 넣습니다.
 */
export function jsonActorHeaders(actor?: ActorContext): Record<string, string> {
  return { "Content-Type": "application/json", ...actorHeaders(actor) };
}

/** 테스트 전용: 선택 상태 초기화 */
export function resetActorForTest(): void {
  current = null;
  listeners.forEach((l) => l());
}
