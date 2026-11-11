// Command Center 대시보드 숫자 (담당: 유수환, 2026-11-11 결정). 화면과 분리해 테스트합니다.
// ① Action Item: 전체 접수 · 1시간 이상 경과 · 상태별 건수(설명 포함)
// ② Fail item: 열린 Error가 있거나 Front Room 결과가 Fail인 건 수 + 사유별 건수
// 판정이 아니라 세기만 합니다. 사유 이름은 Back Room Error 탭과 같은 한글을 씁니다.
import type { ActionItemStatus } from "@/shared/contracts";
import { CLOSED_TICKET_STATUSES, ERROR_REASON_LABEL } from "@/features/back-room/logic";
import type { FrontRoomResultValue } from "@/features/front-room/results";

/** 상태 칸 아래 한 줄 설명 — 지금 누가 무엇을 기다리는지 */
export const STATUS_HELP: Record<ActionItemStatus, string> = {
  DRAFT: "요청에서 뽑힘 · Back Room Lead 확인 대기",
  CONFIRMED: "범위 확정 · 부서 배정 중",
  ASSIGNED: "담당자 배정 · 아직 검색 전",
  COLLECTING: "담당자가 Top 5에서 증빙 수집",
  SUBMITTED: "제출됨 · 서버 규칙 검증 중",
  QA_REVIEW: "책임자 검토 대기",
  AUDIT_READY: "검토 통과 · 일정·제시 대기",
};

export interface FailTicket {
  action_item_id: string;
  error_code: string;
  status: string;
}

export interface FailSummary {
  /** Fail item = 열린 Error가 있거나 마지막 Front Room 결과가 Fail인 Action Item 수 (한 건은 한 번만) */
  items: number;
  /** 열린 Error 티켓 수 */
  openTickets: number;
  /** 마지막 Front Room 결과가 Fail인 건 수 */
  frontRoomFail: number;
  /** 사유별 건수, 많은 순 (같으면 이름순). Front Room Fail도 한 사유로 셈 */
  reasons: { reason: string; count: number }[];
}

export const FRONT_ROOM_FAIL_REASON = "Front Room Fail";

export function failSummary(tickets: readonly FailTicket[], lastResult: ReadonlyMap<string, FrontRoomResultValue>): FailSummary {
  const open = tickets.filter((t) => !CLOSED_TICKET_STATUSES.has(t.status));
  const failed = [...lastResult].filter(([, r]) => r === "FAIL").map(([id]) => id);
  const counts = new Map<string, number>();
  for (const t of open) {
    const reason = ERROR_REASON_LABEL[t.error_code] ?? t.error_code;
    counts.set(reason, (counts.get(reason) ?? 0) + 1);
  }
  if (failed.length) counts.set(FRONT_ROOM_FAIL_REASON, failed.length);
  return {
    items: new Set([...open.map((t) => t.action_item_id), ...failed]).size,
    openTickets: open.length,
    frontRoomFail: failed.length,
    reasons: [...counts].map(([reason, count]) => ({ reason, count })).sort((a, b) => b.count - a.count || a.reason.localeCompare(b.reason, "ko")),
  };
}
