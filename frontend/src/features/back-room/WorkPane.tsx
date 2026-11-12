// Back Room 작업 창 (담당: 유수환, 2026-11-11 · 2026-11-12 클릭 줄이기). 고른 건의 상태에 따라 제목을 바꿉니다.
//  - 수집(배정 완료·수집 중): 관련 문서 Top 5를 바로 보여 주고, 문서마다 PDF 열기·제출 (QuickTop5, 유수환 — 검색·증빙 API 호출만)
//  - 검토·공개 승인·보완: 증빙 패널 (신예림, EvidencePanel) 그대로 (파일 수정 없음)
import type { ActionItem, ActorContext, Person } from "@/shared/contracts";
import { Button } from "@/shared/ui/button";
import { ActionStatusBadge } from "@/features/action-items/ActionStatusBadge";
import { reassignMode } from "@/features/action-items/cardLogic";
import { personName } from "@/features/action-items/people";
import { EvidencePanel } from "@/features/evidence/EvidencePanel";
import { ERROR_KIND_LABEL, workModeOf, type ErrorRow, type WorkMode } from "./logic";
import { QuickTop5 } from "./QuickTop5";

const TITLE: Record<WorkMode, string> = {
  PRE_ASSIGNMENT: "Front Room 확인 대기",
  COLLECT: "관련 문서 Top 5",
  VALIDATING: "검증 중",
  REVIEW: "제출 문서 확인",
  RELEASE: "공개 승인",
  FIX: "보완",
};

interface Props {
  item: ActionItem;
  error: ErrorRow | null;
  people: readonly Person[];
  me: ActorContext;
  onClose: () => void;
  onReassign: () => void;
}

export function WorkPane({ item, error, people, me, onClose, onReassign }: Props) {
  const mode = workModeOf(item, !!error);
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
            <ActionStatusBadge status={item.status} />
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
        {mode === "COLLECT" && (
          <div className="space-y-3">
            <Panel title="관련 문서 Top 5">
              <QuickTop5 item={item} />
            </Panel>
            {/* 제출한 증빙·오류·문제 보고는 필요할 때만 펼침 (증빙 패널, 신예림) */}
            <details className="rounded-lg border border-line">
              <summary className="cursor-pointer px-3 py-2 text-sm font-semibold">제출한 증빙 · 오류 목록</summary>
              <EvidencePanel />
            </details>
          </div>
        )}
        {mode !== "COLLECT" && mode !== "PRE_ASSIGNMENT" && (
          <Panel title={TITLE[mode]}>
            <EvidencePanel />
          </Panel>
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
