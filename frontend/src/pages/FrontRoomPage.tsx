// Front Room — 감사 요청 접수 (ADR-007 2~4단계, 담당: 유수환)
// 대화 기록 → 감사 요청 등록 → Action Item 추출(DRAFT) → 사용자 확인 → 부서 매핑(ASSIGNED)
import { ChatPanel } from "@/features/front-room/ChatPanel";
import { ActionItemReview } from "@/features/front-room/ActionItemReview";

export function FrontRoomPage() {
  return (
    <div className="grid h-full grid-cols-[1.1fr_1fr] gap-4">
      <ChatPanel />
      <ActionItemReview />
    </div>
  );
}
