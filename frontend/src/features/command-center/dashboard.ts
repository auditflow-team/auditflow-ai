// Command Center 대시보드 숫자 (담당: 유수환, 2026-11-11 결정). 화면과 분리해 테스트합니다.
// ① Action Item: 전체 접수 · 1시간 넘게 경과 · 상태별 건수(설명 포함)
// ② Error item: 열린 Error가 있는 건 수 + 사유 7가지별 건수 — 한 건은 대표 사유 1개로만 셈 (합계 = 건수, 2026-11-12)
// 판정이 아니라 세기만 합니다. 사유 이름은 Back Room Error 탭과 같은 한글을 씁니다.
import type { ActionItemStatus } from "@/shared/contracts";
import { ERROR_REASON_LABEL, openTicketsByItem } from "@/features/back-room/logic";
import type { AuditOutcome } from "@/features/front-room/results";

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

/** 사유 7가지 (Error Ticket error_code 순서) 와 한 줄 설명. 0건이어도 모두 보여 줍니다 */
export const ERROR_REASON_HELP: Record<string, string> = {
  DOC_MISSING: "필수 증빙·원자료가 빠짐",
  WRONG_VERSION: "최신 승인본이 아닌 이전 버전",
  SCOPE_MISMATCH: "제품·Lot·변경번호가 이 건과 다름",
  UNAPPROVED: "승인 전 검토본·초안",
  RESTRICTED: "내부 전용 · 감사 공개 불가",
  POTENTIAL_GAP: "규칙으로 판단 못 함 · 사람이 확인 (경고)",
  OTHER: "사람이 만든 티켓 (책임자 반려 · 문제 보고)",
};

export interface ErrorTicketLite {
  id: string;
  action_item_id: string;
  error_code: string;
  severity: string;
  status: string;
  created_at: string;
}

export interface ErrorSummary {
  /** Error item = 열린 Error가 하나라도 있는 Action Item 수 (한 건은 한 번만) */
  items: number;
  /** 열린 Error 티켓 수 */
  openTickets: number;
  /** 사유 7가지를 정해진 순서로 (0건 포함), 목록에 없는 코드는 뒤에 붙임. count = 그 사유가 대표인 건 수 (합계 = items) */
  reasons: { code: string; label: string; help: string; count: number }[];
}

export function errorSummary(tickets: readonly ErrorTicketLite[]): ErrorSummary {
  const byItem = openTicketsByItem(tickets.map((t) => ({ ...t, message: "", created_stage: null, created_by: null, ticket_reason: null })));
  const counts = new Map<string, number>();
  for (const { representative } of byItem.values()) counts.set(representative.error_code, (counts.get(representative.error_code) ?? 0) + 1);
  const codes = [...Object.keys(ERROR_REASON_LABEL), ...[...counts.keys()].filter((c) => !(c in ERROR_REASON_LABEL))];
  return {
    items: byItem.size,
    openTickets: [...byItem.values()].reduce((n, g) => n + g.all.length, 0),
    reasons: codes.map((code) => ({
      code,
      label: ERROR_REASON_LABEL[code] ?? code,
      help: ERROR_REASON_HELP[code] ?? "",
      count: counts.get(code) ?? 0,
    })),
  };
}

/**
 * ③ Front Room 결과 (2026-11-11, 2026-11-14 갱신): 감사 완료(결과가 기록된 건 전체 = 감사 완료 표시 + Pass + Fail) · Pass · Fail 전체 · Fail 분류
 * 2026-11-14: Post-Audit에서 Fail을 Major/Minor로 나눔 — Front Room 결과 fail_severity (contracts §5-H, results.ts outcomeOf).
 * 분류 전 Fail = Considering.
 */
export interface ResultSummary {
  done: number;
  pass: number;
  fail: number;
  considering: number;
  minor: number | null;
  major: number | null;
}

export function resultSummary(outcomes: ReadonlyMap<string, AuditOutcome | null>): ResultSummary {
  const values = [...outcomes.values()];
  const n = (o: AuditOutcome) => values.filter((v) => v === o).length;
  const pass = n("PASS");
  const considering = n("FAIL_CONSIDERING");
  const minor = n("FAIL_MINOR");
  const major = n("FAIL_MAJOR");
  const fail = considering + minor + major;
  return { done: n("AUDITED") + pass + fail, pass, fail, considering, minor, major };
}
