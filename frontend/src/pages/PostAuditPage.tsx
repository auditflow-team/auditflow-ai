// Post-Audit (담당: 유수환)
// 2026-11-14 화면 피드백: 탭 두 개
//  - 감사 완료: Front Room에서 결과가 기록된 건 목록 · 필터(감사 완료 / Pass / Fail–검토 중 / Fail–Major / Fail–Minor) · 결과 지정 (QA 서기)
//  - 감사 종료: 미완료 목록 + QA Head 감사 종료 + ZIP Export 아이콘
// - 감사 종료: 신예림 API(POST /audit-sessions/{id}/close, contracts §3.5)를 호출만 함
// - ZIP Export: 유수환 API(POST /audit-sessions/{id}/export, contracts §7). 서버가 요청마다 Release Gate를 다시 거침
// - 화면에서 공개 여부를 판단하지 않음. 감사 종료 ≠ 공개 승인
import { useSearchParams } from "react-router-dom";
import { cn } from "@/shared/lib/utils";
import { AuditedResults } from "@/features/post-audit/AuditedResults";
import { CloseSessionCard } from "@/features/post-audit/CloseSessionCard";
import { MOCK_SESSION } from "@/mocks";

type Tab = "audited" | "close";
const TABS: { id: Tab; label: string }[] = [
  { id: "audited", label: "감사 완료" },
  { id: "close", label: "감사 종료" },
];

export function PostAuditPage() {
  const sessionId = MOCK_SESSION.audit_session_id;
  const [params, setParams] = useSearchParams();
  const tab: Tab = params.get("tab") === "close" ? "close" : "audited";
  const setTab = (t: Tab) =>
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        if (t === "close") next.set("tab", t);
        else next.delete("tab");
        return next;
      },
      { replace: true },
    );

  return (
    <div className="flex h-full min-h-0 flex-col gap-3">
      <div role="tablist" aria-label="Post-Audit" className="flex gap-1">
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
        {tab === "audited" ? (
          <AuditedResults sessionId={sessionId} />
        ) : (
          <div className="max-w-3xl">
            <CloseSessionCard sessionId={sessionId} />
          </div>
        )}
      </div>
    </div>
  );
}
