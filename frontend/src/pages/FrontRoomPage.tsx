// Front Room (담당: 유수환)
// · 요청 접수 (ADR-007 2~4단계): 대화 기록 → 감사 요청 등록 → Action Item 추출(DRAFT) → 사용자 확인 → 부서 매핑(ASSIGNED)
// · 문서 제시 (contracts §5-G): AUDIT_READY Action Item의 제출 증빙을 감독관에게 보여줌 — 서버가 요청마다 Release Gate 판정
import { useState } from "react";
import { cn } from "@/shared/lib/utils";
import { ChatPanel } from "@/features/front-room/ChatPanel";
import { ActionItemReview } from "@/features/front-room/ActionItemReview";
import { PresentationPanel } from "@/features/front-room/PresentationPanel";

const TABS = [
  { id: "intake", label: "요청 접수" },
  { id: "present", label: "문서 제시 (감사 대기 건)" },
] as const;
type Tab = (typeof TABS)[number]["id"];

export function FrontRoomPage() {
  const [tab, setTab] = useState<Tab>("intake");
  return (
    <div className="flex h-full min-h-0 flex-col gap-3">
      <div role="tablist" aria-label="Front Room" className="flex gap-1">
        {TABS.map((t) => (
          <button
            key={t.id}
            type="button"
            role="tab"
            aria-selected={tab === t.id}
            onClick={() => setTab(t.id)}
            className={cn("rounded-lg px-3 py-1.5 text-sm", tab === t.id ? "bg-navy text-white" : "text-ink hover:bg-canvas")}
          >
            {t.label}
          </button>
        ))}
      </div>
      <div className="min-h-0 flex-1">
        {tab === "intake" ? (
          <div className="grid h-full grid-cols-[1.1fr_1fr] gap-4">
            <ChatPanel />
            <ActionItemReview />
          </div>
        ) : (
          <PresentationPanel />
        )}
      </div>
    </div>
  );
}
