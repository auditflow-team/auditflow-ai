// 화면 단계 이름 (담당: 유수환, 2026-11-13 ADR-018). DB 상태 값(contracts §4.1)은 그대로 두고 화면에서만 묶어 보여 줍니다.
// 배정 완료 → (보완 중) → 검토 중 → QA 검토 → 일정 수립 중 → 감사 대기 중 → Pass/Fail
//  - 2026-11-14 결정: [제출]해야 검토 중. 제출 전(ASSIGNED·COLLECTING)은 배정 완료,
//    COLLECTING인데 열린 BLOCKING 오류가 있으면(반려·QA Fail·규칙 검증 막힘) 보완 중
//  - 검토 중 = 제출됨(SUBMITTED) + 책임자 검토(QA_REVIEW)
//  - AUDIT_READY는 서버가 주는 qa_approved(QA 승인됨)·scheduled(확정 일정)와 Front Room 결과로 나눔
import type { ActionItem } from "@/shared/contracts";

export const STAGES = ["확인 대기", "배정 완료", "보완 중", "검토 중", "QA 검토", "일정 수립 중", "감사 대기 중", "Pass", "Fail"] as const;
export type Stage = (typeof STAGES)[number];
/** Command Center 진행 칸 (Pass·Fail은 Front Room 결과 줄에서 따로 셈) */
export const PIPELINE_STAGES = STAGES.slice(0, 7) as readonly Stage[];

export const STAGE_HELP: Partial<Record<Stage, string>> = {
  "확인 대기": "요청에서 뽑힘 · Back Room Lead 확인 대기",
  "배정 완료": "담당자 배정 · 문서 고르기·PDF 올리기 (제출 전)",
  "보완 중": "반려·QA Fail·규칙 검증으로 돌아와 담당자가 고치는 중",
  "검토 중": "제출됨 · 책임자 확인 중",
  "QA 검토": "책임자 승인 · QA 확인 대기",
  "일정 수립 중": "QA 승인 · 일정 담당자가 배치",
  "감사 대기 중": "일정 확정 · Front Room 제시 대기",
};

/** 열린 BLOCKING 오류가 있는 Action Item id (보완 중 판단용). tickets는 열린 티켓 목록 */
export function fixingIds(tickets: readonly { action_item_id: string; severity: string; status: string }[]): Set<string> {
  return new Set(tickets.filter((t) => t.severity === "BLOCKING" && t.status !== "RESOLVED" && t.status !== "REJECTED").map((t) => t.action_item_id));
}

export const STAGE_TONE: Record<Stage, "amber" | "neutral" | "navy" | "front" | "ok" | "bad"> = {
  "확인 대기": "amber",
  "배정 완료": "navy",
  "보완 중": "bad",
  "검토 중": "navy",
  "QA 검토": "front",
  "일정 수립 중": "amber",
  "감사 대기 중": "ok",
  Pass: "ok",
  Fail: "bad",
};

/** result: 그 건의 마지막 Front Room 결과 (없으면 undefined) · fixing: 열린 BLOCKING 오류가 있음 (fixingIds) */
export function stageOf(item: Pick<ActionItem, "status" | "qa_approved" | "scheduled">, result?: string, fixing = false): Stage {
  switch (item.status) {
    case "DRAFT":
    case "CONFIRMED":
      return "확인 대기";
    case "ASSIGNED":
      return "배정 완료";
    case "COLLECTING":
      return fixing ? "보완 중" : "배정 완료";
    case "AUDIT_READY":
      if (!item.qa_approved) return "QA 검토";
      if (result === "PASS") return "Pass";
      if (result === "FAIL") return "Fail";
      return item.scheduled ? "감사 대기 중" : "일정 수립 중";
    default:
      return "검토 중";
  }
}
