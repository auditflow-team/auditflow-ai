// Back Room 작업 창 (담당: 유수환, 2026-11-11). 고른 건의 상태에 따라 제목·안내를 바꾸고,
// 실제 작업 패널은 각 담당자 것을 그대로 씁니다 (파일 수정 없음):
//  - 관련 문서 Top 5: 검색 패널 (최윤지, PrecheckedSearchPanel)
//  - 증빙 선택·제출 · 오류 목록 · QA 검토(책임자 검토·공개 승인): 증빙 패널 (신예림, EvidencePanel)
import type { ActionItem, ActorContext, Person } from "@/shared/contracts";
import { Badge } from "@/shared/ui/badge";
import { Button } from "@/shared/ui/button";
import { cn } from "@/shared/lib/utils";
import { ROLE_LABEL } from "@/app/RoleSwitcher";
import { ActionStatusBadge } from "@/features/action-items/ActionStatusBadge";
import { reassignMode } from "@/features/action-items/cardLogic";
import { personName } from "@/features/action-items/people";
import { EvidencePanel } from "@/features/evidence/EvidencePanel";
import { PrecheckedSearchPanel } from "@/features/search/PrecheckedSearchPanel";
import { useState } from "react";
import { ERROR_KIND_LABEL, suggestedQuery, whoActs, workModeOf, type ErrorRow, type WorkMode } from "./logic";

const TITLE: Record<WorkMode, string> = {
  PRE_ASSIGNMENT: "Front Room 확인 대기",
  COLLECT: "관련 문서 Top 5",
  VALIDATING: "검증 중",
  REVIEW: "제출 문서 확인",
  RELEASE: "공개 승인",
  FIX: "보완",
};

/** 오른쪽 증빙 패널에서 누를 탭과 버튼 (패널은 신예림 담당이라 탭을 자동으로 바꾸지 않고 안내만) */
const GUIDE: Record<WorkMode, string> = {
  PRE_ASSIGNMENT: "아직 배정 전입니다. Front Room 요청 접수에서 범위를 확인하고 '확인'을 누르면 부서·담당자가 배정됩니다.",
  COLLECT: "① 왼쪽 검색에서 [후보로 보내기] → ② 증빙 패널 '증빙' 탭에서 [선택] → ③ [제출하고 검증]. 미리 검사 배지는 참고용이고 최종 판정은 제출 때 서버가 합니다.",
  VALIDATING: "서버가 규칙 검증 중입니다. 통과하면 검토 대기, 막히면 Error 탭에 🤖로 나타납니다.",
  REVIEW: "증빙 패널 'QA 검토' 탭에서 제출 문서를 보고 [QA 승인](= 책임자 검토 승인 → 감사 대기) 또는 [반려](사유 필수 → 수집 중, Error 탭에 👤).",
  RELEASE: "증빙 패널 'QA 검토' 탭에서 문서 버전마다 [공개 승인] 또는 [무효화]. 공개 승인된 문서만 Front Room에서 열리고 ZIP에 들어갑니다. 감사 대기 ≠ 공개 승인.",
  FIX: "증빙 패널 '오류 목록' 탭에서 티켓을 [수정 중] → [재검증 요청]으로 옮기고, '증빙' 탭에서 문제 문서를 [제외]한 뒤 다시 골라 [제출하고 검증]. 파일 업로드는 표시만(Mock).",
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
  const who = whoActs(item, mode, me);
  const reassign = reassignMode(item, me);
  const scope = [item.product_code, item.lot_code, item.change_number].map((v) => v ?? "제한 없음").join(" / ");
  const whoText =
    who.role === "SYSTEM"
      ? "자동 처리"
      : `${who.person ? `${personName(people, who.person) ?? who.person} · ` : ""}${ROLE_LABEL[who.role] ?? who.role}`;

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
          <b className="font-semibold text-ink">{item.display_no ?? "—"} {item.title}</b> · 범위 {scope} · 담당 {personName(people, item.assignee_id) ?? "—"} → 책임자{" "}
          {personName(people, item.reviewer_id) ?? "—"}
        </p>
        {error && (
          <p className="rounded-md bg-bad-soft px-2 py-1.5 text-xs text-bad">
            {ERROR_KIND_LABEL[error.kind]} · {error.reason} — {error.detail}
          </p>
        )}
        <div className={cn("rounded-md px-2 py-1.5 text-xs", who.canAct ? "bg-ok-soft text-ok" : "bg-amber-soft text-amber")}>
          <span className="font-semibold">진행할 사람: {whoText}</span>
          {who.role !== "SYSTEM" &&
            (who.canAct ? " — 지금 역할로 진행할 수 있습니다." : " — 오른쪽 위 역할 전환에서 이 사람·역할로 바꿔야 버튼이 동작합니다 (다른 역할은 서버가 거절).")}
        </div>
        <p className="text-xs text-muted">{GUIDE[mode]}</p>
      </header>
      <div className={cn("grid min-h-0 flex-1 gap-3 overflow-auto p-3", mode === "COLLECT" ? "grid-cols-2" : "grid-cols-1")}>
        {mode === "COLLECT" && (
          <Panel title="관련 문서 Top 5" owner="최윤지">
            <Top5Hint item={item} />
            <PrecheckedSearchPanel actionItem={item} />
          </Panel>
        )}
        {mode !== "PRE_ASSIGNMENT" && (
          <Panel title={mode === "COLLECT" ? "증빙 선택 · 제출" : "증빙 · 오류 목록 · QA 검토"} owner="신예림">
            <EvidencePanel />
          </Panel>
        )}
        {mode === "PRE_ASSIGNMENT" && <p className="p-6 text-center text-sm text-muted">배정되면 여기에서 검색·증빙 작업을 합니다.</p>}
      </div>
    </section>
  );
}

/** Top 5 확인 안내 (유수환). 검색 패널(최윤지)은 그대로 두고 위에 추천 검색어와 확인 포인트만 보여 줍니다. 결과를 꾸며 내지 않습니다. */
function Top5Hint({ item }: { item: ActionItem }) {
  const query = suggestedQuery(item);
  const [copied, setCopied] = useState(false);
  const copy = () => {
    void navigator.clipboard?.writeText(query).then(
      () => setCopied(true),
      () => setCopied(false),
    );
  };
  return (
    <div className="space-y-1.5 border-b border-line bg-canvas px-3 py-2 text-xs text-muted">
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-semibold text-ink">추천 검색어</span>
        <code className="rounded bg-surface px-1.5 py-0.5 text-ink">{query}</code>
        <Button size="sm" variant="outline" onClick={copy}>
          {copied ? "복사됨" : "복사"}
        </Button>
      </div>
      <ul className="list-disc space-y-0.5 pl-4">
        <li>검색 결과 5건마다 문서 번호·버전·미리 검사 배지를 보고, 열어서(PDF) 내용이 이 건에 맞는지 확인한 뒤 [후보로 보내기].</li>
        <li>검색 순위 ≠ 증빙 적격. 미승인·제한 문서도 결과에 나올 수 있고, 제출 때 서버 규칙 검증이 막습니다.</li>
        <li>"검색 결과를 불러오지 못했습니다"가 나오면 이 PC에 검색(모델·색인)이 준비되지 않은 것입니다 — 시연 가이드의 'Top 5 준비'를 따르세요.</li>
      </ul>
    </div>
  );
}

function Panel({ title, owner, children }: { title: string; owner: string; children: React.ReactNode }) {
  return (
    <div className="flex min-h-[420px] flex-col rounded-lg border border-line">
      <div className="flex items-center justify-between border-b border-line px-3 py-2">
        <h3 className="text-sm font-semibold">{title}</h3>
        <Badge>담당 {owner}</Badge>
      </div>
      <div className="min-h-0 flex-1 overflow-auto">{children}</div>
    </div>
  );
}
