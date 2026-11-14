// 책임자 반려·담당자 오류 등록 사유 고르기 (담당: 유수환, 2026-11-13 화면 피드백).
// 서버 API는 그대로 자유 문장 하나(`reason` → 티켓의 ticket_reason)를 받습니다. 화면은 7가지 중 하나만 고르게 하고,
// 고른 사유 이름을 그 문장으로 보냅니다 (ETC만 "ETC: 직접 적은 사유"). Back Room Error 목록은 이 이름을 읽어 사유 칸에 씁니다.
// '공개 제한'은 반려 사유에서 빼고 'DI 위반'(Data Integrity)을 넣었습니다. 규칙 엔진 코드 RESTRICTED(공개 제한)는 그대로입니다.

export const REJECT_REASONS = ["누락", "구버전", "범위 불일치", "미승인", "DI 위반", "확인 필요", "ETC"] as const;
export type RejectReason = (typeof REJECT_REASONS)[number];

const ETC_PREFIX = "ETC: ";

/** 서버로 보낼 반려 사유 문장. ETC인데 사유를 안 적었으면 null (보낼 수 없음) */
export function rejectReasonText(choice: RejectReason, etcText: string): string | null {
  if (choice !== "ETC") return choice;
  const text = etcText.trim();
  return text ? `${ETC_PREFIX}${text}` : null;
}

/** 저장된 반려 사유 문장 → 사유 이름. 고른 이름과 똑같으면 그 이름, 그 밖(직접 적은 사유·예전 자유 입력)은 ETC */
export function rejectReasonLabel(ticketReason: string | null | undefined): RejectReason {
  const text = (ticketReason ?? "").trim();
  return (REJECT_REASONS as readonly string[]).includes(text) && text !== "ETC" ? (text as RejectReason) : "ETC";
}
