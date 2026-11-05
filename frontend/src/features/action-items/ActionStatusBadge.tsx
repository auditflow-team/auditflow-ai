import { Badge } from "@/shared/ui/badge";
import type { ActionItemStatus } from "@/shared/contracts";

// 화면 표시용 한글 라벨 (UI 자율). 값 자체는 contracts §4.1 enum 그대로 사용.
const LABEL: Record<ActionItemStatus, string> = {
  DRAFT: "확인 필요",
  CONFIRMED: "확인 완료",
  ASSIGNED: "부서 배정",
  COLLECTING: "증빙 수집",
  SUBMITTED: "검증 대상",
  QA_REVIEW: "QA 검토",
  AUDIT_READY: "감사 준비 완료",
};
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
