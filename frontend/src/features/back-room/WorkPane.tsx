// Back Room 작업 창 (담당: 유수환, 2026-11-11 · 2026-11-12 클릭 줄이기 · 2026-11-13 단계 탭 · 2026-11-14 화면 개편)
// 2026-11-14 화면 피드백 — 어느 목록에서 골랐는지에 따라 탭이 다릅니다:
//   Action Item 목록 → [증빙] [검토]
//      증빙: 원문 질문 → 관련 문서 Top 5(한 줄 카드 + 미리 검사 배지) → 제출한 증빙(제출) → PDF 올리기 → Error Item으로 이관(사유 필수)
//      검토: 책임자 확인 — 담당자가 고른 문서 PDF 보기 → 제출(→ QA 검토) / Error Item으로 이관(사유 필수)
//   Error Item 목록 → [Error]만: 머리글 '보완' + 건 + 원문 질문, PDF 올리기(맨 위) · 오류 이력(관련 문서 PDF) — 2026-11-14
//   QA Review 목록 → [QA 검토]만: 검토와 같은 구조 → 제출(QA 승인 → 일정 수립 중) / Error Item으로 이관
// 판정은 모두 서버가 합니다 (증빙·검증·승인 API 호출만).
import { useState } from "react";
import type { ActionItem, ActorContext, Person } from "@/shared/contracts";
import { cn } from "@/shared/lib/utils";
import { Button } from "@/shared/ui/button";
import { Badge } from "@/shared/ui/badge";
import { STAGE_TONE, stageOf } from "@/features/action-items/stage";
import { reassignMode } from "@/features/action-items/cardLogic";
import { personName } from "@/features/action-items/people";
import { EvidencePanel, type EvidenceView } from "@/features/evidence/EvidencePanel";
import { ERROR_KIND_LABEL, workModeOf, type ErrorRow } from "./logic";
import type { ListTab } from "./BackRoomList";
import { OriginalQuestion } from "./OriginalQuestion";
import { QuickTop5 } from "./QuickTop5";

const TABS_OF: Record<ListTab, { id: EvidenceView; label: string }[]> = {
  items: [
    { id: "evidence", label: "증빙" },
    { id: "review", label: "검토" },
  ],
  errors: [{ id: "error", label: "Error" }],
  qa: [{ id: "qa", label: "QA 검토" }],
};

/** Action Item 목록에서 골랐을 때 처음 열 탭: 책임자 확인 단계(QA_REVIEW)면 검토, 그 밖에는 증빙 */
export const firstTabOf = (source: ListTab, item: Pick<ActionItem, "status">): EvidenceView =>
  source === "errors" ? "error" : source === "qa" ? "qa" : item.status === "QA_REVIEW" ? "review" : "evidence";

interface Props {
  item: ActionItem;
  error: ErrorRow | null;
  /** 열린 BLOCKING 오류가 있음 → 단계 '보완 중' */
  fixing?: boolean;
  /** 보완 중일 때 Error Item 목록에서 열 그 건의 오류 (Top 5 대신 안내 버튼, 2026-11-17) */
  fixTicketId?: string | null;
  /** 어느 목록에서 골랐는지 (탭 구성이 달라짐) */
  source: ListTab;
  people: readonly Person[];
  me: ActorContext;
  onClose: () => void;
  onReassign: () => void;
  /** Error Item 이관·QA 승인 막힘 → 왼쪽 Error Item 목록의 그 티켓으로 */
  onGoToError: (ticketId: string) => void;
}

export function WorkPane({ item, error, source: rawSource, people, me, onClose, onReassign, onGoToError, fixing = false, fixTicketId = null }: Props) {
  const source: ListTab = error ? "errors" : rawSource;
  const mode = workModeOf(item, source === "errors");
  const tabs = TABS_OF[source];
  const [step, setStep] = useState<EvidenceView>(firstTabOf(source, item));
  const editable = item.status === "ASSIGNED" || item.status === "COLLECTING";
  const reassign = reassignMode(item, me);
  const title = source === "errors" ? "보완" : source === "qa" ? "QA 검토" : step === "review" ? "검토" : "증빙";

  return (
    <section aria-label={title} className="flex h-full min-h-0 flex-col rounded-xl border border-line bg-surface">
      <header className="space-y-2 border-b border-line px-4 py-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-lg font-bold">
            {title} <span className="text-base font-semibold text-ink">· {item.display_no ?? "—"} {item.title}</span>
          </h2>
          <div className="flex items-center gap-2">
            {reassign && (
              <Button size="sm" variant="outline" onClick={onReassign}>
                {reassign === "SELF" ? "담당자 변경" : "재배정"}
              </Button>
            )}
            <Badge tone={STAGE_TONE[stageOf(item, undefined, fixing)]}>{stageOf(item, undefined, fixing)}</Badge>
            <Button size="sm" variant="ghost" onClick={onClose} aria-label="작업 창 닫기">
              닫기 ✕
            </Button>
          </div>
        </div>
        <p className="text-xs text-muted">
          담당 {personName(people, item.assignee_id) ?? "—"} → 책임자 {personName(people, item.reviewer_id) ?? "—"}
        </p>
        <OriginalQuestion item={item} />
        {error && (
          <p className="rounded-md bg-bad-soft px-2 py-1.5 text-xs text-bad">
            {ERROR_KIND_LABEL[error.kind]} · {error.reason} — {error.detail}
          </p>
        )}
      </header>
      <div className="min-h-0 flex-1 overflow-auto p-3">
        {mode === "PRE_ASSIGNMENT" ? (
          <p className="p-6 text-center text-sm text-muted">배정되면 여기에서 관련 문서를 확인하고 제출합니다.</p>
        ) : (
          <div className="space-y-3">
            {tabs.length > 1 && (
              <div role="tablist" aria-label="작업 탭" className="flex gap-1">
                {tabs.map((t) => (
                  <button
                    key={t.id}
                    type="button"
                    role="tab"
                    aria-selected={step === t.id}
                    onClick={() => setStep(t.id)}
                    className={cn(
                      "rounded-xl border-2 px-3 py-1.5 text-sm font-semibold",
                      step === t.id ? "border-navy bg-navy text-white" : "border-line bg-surface text-ink hover:border-navy",
                    )}
                  >
                    {t.label}
                  </button>
                ))}
              </div>
            )}
            {/* 2026-11-17 결정(A안): Top 5 추천은 처음 증빙을 고를 때만. 보완 중(반려·QA Fail·규칙 검증)은 사람이 Error Item에서 PDF로 보완 */}
            {step === "evidence" && editable && !fixing && (
              <Panel title="관련 문서 Top 5">
                <QuickTop5 item={item} />
              </Panel>
            )}
            {step === "evidence" && editable && fixing && (
              <div role="status" className="flex items-center justify-between gap-2 rounded-lg bg-bad-soft px-3 py-2 text-xs text-bad">
                <span>보완 중인 건입니다. 관련 문서 Top 5 대신 Error Item에서 오류 이력을 보고 PDF를 올려 보완하세요.</span>
                {fixTicketId && (
                  <Button size="sm" variant="outline" className="shrink-0" onClick={() => onGoToError(fixTicketId)}>
                    Error Item에서 보완
                  </Button>
                )}
              </div>
            )}
            <Panel title={PANEL_TITLE[step]}>
              <EvidencePanel view={step} onGoToError={onGoToError} />
            </Panel>
          </div>
        )}
      </div>
    </section>
  );
}

const PANEL_TITLE: Record<EvidenceView, string> = {
  evidence: "추가",
  review: "책임자 확인 — 제출 문서",
  qa: "QA 검토 — 제출 문서",
  error: "Error — 보완",
};

function Panel({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="flex flex-col rounded-lg border border-line">
      <div className="border-b border-line px-3 py-2">
        <h3 className="text-sm font-semibold">{title}</h3>
      </div>
      <div className="min-h-0 flex-1 overflow-auto">{children}</div>
    </div>
  );
}
