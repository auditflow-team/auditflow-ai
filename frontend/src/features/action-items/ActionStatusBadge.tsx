import { Badge } from "@/shared/ui/badge";
import type { ActionItemStatus } from "@/shared/contracts";

// 화면 표시용 한글 라벨 (UI 자율). 값 자체는 contracts §4.1 enum 그대로 사용.
// 2026-11-06 결정: 7개 상태를 묶지 않고 각각 따로 표시. Front Room 결과(감사 중·Pass·Fail)는 상태가 아니라 §5-H 결과로 따로 표시.
export const STATUS_LABEL: Record<ActionItemStatus, string> = {
  DRAFT: "확인 대기",
  CONFIRMED: "확정",
  ASSIGNED: "배정 완료",
  COLLECTING: "수집 중",
  SUBMITTED: "검증 중",
  QA_REVIEW: "검토 대기",
  AUDIT_READY: "감사 대기",
};
const LABEL = STATUS_LABEL;
const TONE = {
  DRAFT: "amber",
  CONFIRMED: "neutral",
  ASSIGNED: "navy",
  COLLECTING: "navy",
  SUBMITTED: "navy",
  QA_REVIEW: "front",
  AUDIT_READY: "ok",
} as const;

export function ActionStatusBadge({ status }: { status: ActionItemStatus }) {
  return (
    <Badge tone={TONE[status]}>
      {LABEL[status]} <span className="opacity-60">{status}</span>
    </Badge>
  );
}
