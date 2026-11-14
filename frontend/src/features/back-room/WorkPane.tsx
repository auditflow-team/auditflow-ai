// Back Room 작업 창 (담당: 유수환, 2026-11-11 · 2026-11-12 클릭 줄이기). 고른 건의 상태에 따라 제목을 바꿉니다.
//  - 수집(배정 완료·수집 중): 관련 문서 Top 5를 바로 보여 주고, 문서마다 PDF 열기·제출 (QuickTop5, 유수환 — 검색·증빙 API 호출만)
//  - 2026-11-13: 단계 탭 ① 증빙(Top 5 + 제출한 증빙) ② Error(보완할 오류 · 오류 등록) ③ QA 검토(책임자 승인·반려 / 공개 승인).
//    처음에는 그 건의 지금 단계 탭이 열림. 고른 건만 보여 주고, 규칙 검증 상세는 숨김 (EvidencePanel view)
//  - 2026-11-13 (ADR-017): ① 증빙·② Error에 PDF 올리기, ③ 감사 대기 건은 QA 검토(QA 승인 / Fail → 담당자 보완). 배지는 화면 단계 이름
import { useState } from "react";
import type { ActionItem, ActorContext, Person } from "@/shared/contracts";
import { cn } from "@/shared/lib/utils";
import { Button } from "@/shared/ui/button";
import { Badge } from "@/shared/ui/badge";
import { STAGE_TONE, stageOf } from "@/features/action-items/stage";
import { reassignMode } from "@/features/action-items/cardLogic";
import { personName } from "@/features/action-items/people";
import { EvidencePanel, type EvidenceView } from "@/features/evidence/EvidencePanel";
import { ERROR_KIND_LABEL, workModeOf, type ErrorRow, type WorkMode } from "./logic";
import { QuickTop5 } from "./QuickTop5";

const TITLE: Record<WorkMode, string> = {
  PRE_ASSIGNMENT: "Front Room 확인 대기",
  COLLECT: "관련 문서 Top 5",
  VALIDATING: "검증 중",
  REVIEW: "제출 문서 확인",
  RELEASE: "QA 검토",
  FIX: "보완",
};

/** 단계 탭 (2026-11-13): ① 증빙 ② Error ③ QA 검토. 처음에는 그 건의 지금 단계가 열림 */
const STEPS: { id: EvidenceView; label: string }[] = [
  { id: "evidence", label: "① 증빙" },
  { id: "error", label: "② Error" },
  { id: "qa", label: "③ QA 검토" },
];
const STEP_OF: Record<WorkMode, EvidenceView | null> = {
  PRE_ASSIGNMENT: null,
  COLLECT: "evidence",
  FIX: "error",
  VALIDATING: "qa",
  REVIEW: "qa",
  RELEASE: "qa",
};

interface Props {
  item: ActionItem;
  error: ErrorRow | null;
  people: readonly Person[];
  me: ActorContext;
  onClose: () => void;
  onReassign: () => void;
  /** 오류 등록·공개 승인 막힘 → 왼쪽 Error 목록의 그 티켓으로 */
  onGoToError: (ticketId: string) => void;
}

export function WorkPane({ item, error, people, me, onClose, onReassign, onGoToError }: Props) {
  const mode = workModeOf(item, !!error);
  const current = STEP_OF[mode];
  const [step, setStep] = useState<EvidenceView | null>(current);
  const editable = item.status === "ASSIGNED" || item.status === "COLLECTING";
  const reassign = reassignMode(item, me);

  return (
    <section aria-label={TITLE[mode]} className="flex h-full min-h-0 flex-col rounded-xl border border-line bg-surface">
      <header className="space-y-2 border-b border-line px-4 py-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-lg font-bold">{TITLE[mode]}</h2>
          <div className="flex items-center gap-2">
            {reassign && (
              <Button size="sm" variant="outline" onClick={onReassign}>
                {reassign === "SELF" ? "담당자 변경" : "재배정"}
              </Button>
            )}
            <Badge tone={STAGE_TONE[stageOf(item)]}>{stageOf(item)}</Badge>
            <Button size="sm" variant="ghost" onClick={onClose} aria-label="작업 창 닫기">
              닫기 ✕
            </Button>
          </div>
        </div>
        <p className="text-xs text-muted">
          <b className="font-semibold text-ink">{item.display_no ?? "—"} {item.title}</b> · 담당 {personName(people, item.assignee_id) ?? "—"} → 책임자{" "}
          {personName(people, item.reviewer_id) ?? "—"}
        </p>
        {error && (
          <p className="rounded-md bg-bad-soft px-2 py-1.5 text-xs text-bad">
            {ERROR_KIND_LABEL[error.kind]} · {error.reason} — {error.detail}
          </p>
        )}
      </header>
      <div className="min-h-0 flex-1 overflow-auto p-3">
        {step && (
          <div className="space-y-3">
            <div role="tablist" aria-label="진행 단계" className="flex gap-1">
              {STEPS.map((st) => (
                <button
                  key={st.id}
                  type="button"
                  role="tab"
                  aria-selected={step === st.id}
                  onClick={() => setStep(st.id)}
                  className={cn(
                    "rounded-xl border-2 px-3 py-1.5 text-sm font-semibold",
                    step === st.id ? "border-navy bg-navy text-white" : "border-line bg-surface text-ink hover:border-navy",
                  )}
                >
                  {st.label}
                  {st.id === current && <span className="ml-1 text-[10px] font-normal opacity-80">지금</span>}
                </button>
              ))}
            </div>
            {step === "evidence" && editable && (
              <Panel title="관련 문서 Top 5">
                <QuickTop5 item={item} />
              </Panel>
            )}
            <Panel title={step === "evidence" ? "제출한 증빙" : step === "error" ? "Error — 보완할 오류 · 오류 등록" : "QA 검토 — 책임자 검토 · QA 승인"}>
              <EvidencePanel view={step} onGoToError={onGoToError} />
            </Panel>
          </div>
        )}
        {mode === "PRE_ASSIGNMENT" && <p className="p-6 text-center text-sm text-muted">배정되면 여기에서 관련 문서를 확인하고 제출합니다.</p>}
      </div>
    </section>
  );
}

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
