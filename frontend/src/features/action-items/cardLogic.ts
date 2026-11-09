// Back Room Action Item 카드의 판단 규칙 (담당: 유수환). 화면과 분리해 테스트합니다.
// 경과 시간 기준과 "내 담당" 기준은 docs/assignment.md "Back Room 카드 표시" (2026-11-09 결정).
import type { ActionItem, ActionItemStatus, ActorContext } from "@/shared/contracts";

/** 이 시간이 넘으면 경과 시간을 주황색으로 (2026-11-09 결정) */
export const ELAPSED_WARN_MINUTES = 60;
/** 사람이 움직여야 하는 상태만 경과 시간 경고 (자동 검증 중 SUBMITTED, 감사 대기 AUDIT_READY는 제외) */
export const ELAPSED_WATCH_STATUSES: ReadonlySet<ActionItemStatus> = new Set(["ASSIGNED", "COLLECTING", "QA_REVIEW"]);
/** 담당자를 바꿀 수 있는 상태 (contracts §3.1 P5) */
export const REASSIGNABLE_STATUSES: ReadonlySet<ActionItemStatus> = new Set(["ASSIGNED", "COLLECTING"]);
/** 배정 전 — Back Room에서는 흐리게 */
export const PRE_ASSIGNMENT_STATUSES: ReadonlySet<ActionItemStatus> = new Set(["DRAFT", "CONFIRMED"]);

type CardItem = Pick<ActionItem, "status" | "status_changed_at" | "assignee_id" | "reviewer_id" | "needs_reassignment">;

/** 지금 상태로 바뀐 뒤 지난 분 (시각이 없거나 잘못되면 null). 재배정해도 다시 시작하지 않음 — 감사관 기준 */
export function elapsedMinutes(status_changed_at: string | undefined, now: number): number | null {
  if (!status_changed_at) return null;
  const t = Date.parse(status_changed_at);
  if (Number.isNaN(t)) return null;
  return Math.max(0, Math.floor((now - t) / 60_000));
}

export function formatElapsed(minutes: number): string {
  if (minutes < 1) return "방금";
  if (minutes < 60) return `${minutes}분째`;
  const h = Math.floor(minutes / 60);
  const m = minutes % 60;
  return m ? `${h}시간 ${m}분째` : `${h}시간째`;
}

/** 주황색으로 보일지: 지켜보는 상태이고 1시간을 넘김 */
export function isOverdue(item: CardItem, now: number): boolean {
  const m = elapsedMinutes(item.status_changed_at, now);
  return m !== null && ELAPSED_WATCH_STATUSES.has(item.status) && m > ELAPSED_WARN_MINUTES;
}

/**
 * 지금 고른 역할 기준 "내 담당" (2026-11-09 결정)
 * - 담당자: 그 건의 담당자 / 책임자: 그 건의 책임자이고 검토 대기 / Back Room Lead: 재배정 필요한 건 / 그 외: 없음
 */
export function isMine(item: CardItem, me: ActorContext): boolean {
  switch (me.role) {
    case "ASSIGNEE":
      return !!item.assignee_id && item.assignee_id === me.actor_id;
    case "REVIEWER":
      return !!item.reviewer_id && item.reviewer_id === me.actor_id && item.status === "QA_REVIEW";
    case "BACK_ROOM_LEAD":
      return !!item.needs_reassignment;
    default:
      return false;
  }
}

/**
 * 담당자 변경 버튼을 보일지 (서버가 다시 확인함 — contracts §3.1 P5)
 * SELF = 담당자 본인 변경, LEAD = 비활성 인원 재배정, null = 버튼 없음
 */
export function reassignMode(item: CardItem, me: ActorContext): "SELF" | "LEAD" | null {
  if (!REASSIGNABLE_STATUSES.has(item.status)) return null;
  if (me.role === "ASSIGNEE" && !!item.assignee_id && item.assignee_id === me.actor_id) return "SELF";
  if (me.role === "BACK_ROOM_LEAD" && item.needs_reassignment) return "LEAD";
  return null;
}

/** Back Room 목록 순서: 내 담당 → 그 밖 → 배정 전. 같은 묶음 안에서는 원래 순서 유지 */
export function sortForActor<T extends CardItem>(items: readonly T[], me: ActorContext): T[] {
  const rank = (i: T) => (isMine(i, me) ? 0 : PRE_ASSIGNMENT_STATUSES.has(i.status) ? 2 : 1);
  return items.map((item, index) => ({ item, index })).sort((a, b) => rank(a.item) - rank(b.item) || a.index - b.index).map((x) => x.item);
}
