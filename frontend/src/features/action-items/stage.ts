// 화면 단계 이름 (담당: 유수환, 2026-11-13 ADR-018). DB 상태 값(contracts §4.1)은 그대로 두고 화면에서만 묶어 보여 줍니다.
// 배정 완료 → 검토 중 → QA 검토 → 일정 수립 중 → 감사 대기 중 → Pass/Fail
//  - 검토 중 = 담당자 수집·제출(COLLECTING·SUBMITTED) + 책임자 검토(QA_REVIEW)
//  - AUDIT_READY는 서버가 주는 qa_approved(QA 승인됨)·scheduled(확정 일정)와 Front Room 결과로 나눔
import type { ActionItem } from "@/shared/contracts";

export const STAGES = ["확인 대기", "배정 완료", "검토 중", "QA 검토", "일정 수립 중", "감사 대기 중", "Pass", "Fail"] as const;
export type Stage = (typeof STAGES)[number];

export const STAGE_TONE: Record<Stage, "amber" | "neutral" | "navy" | "front" | "ok" | "bad"> = {
  "확인 대기": "amber",
  "배정 완료": "navy",
  "검토 중": "navy",
  "QA 검토": "front",
  "일정 수립 중": "amber",
  "감사 대기 중": "ok",
  Pass: "ok",
  Fail: "bad",
};

/** result: 그 건의 마지막 Front Room 결과 (없으면 undefined) */
export function stageOf(item: Pick<ActionItem, "status" | "qa_approved" | "scheduled">, result?: string): Stage {
  switch (item.status) {
    case "DRAFT":
    case "CONFIRMED":
      return "확인 대기";
    case "ASSIGNED":
      return "배정 완료";
    case "AUDIT_READY":
      if (!item.qa_approved) return "QA 검토";
      if (result === "PASS") return "Pass";
      if (result === "FAIL") return "Fail";
      return item.scheduled ? "감사 대기 중" : "일정 수립 중";
    default:
      return "검토 중";
  }
}
