import { useEffect, useRef, useState, type FormEvent } from "react";
import type { ActionItem, EvidenceCandidate, SearchHit } from "@/shared/contracts";
import { sameDocRef, useBackRoomContext } from "@/features/back-room-frame/BackRoomContext";
import { searchDocuments } from "./searchApi";
import { ApiError } from "@/shared/api/client";
import { USE_MOCK } from "@/mocks";
import { Button } from "@/shared/ui/button";
import { BackRoomPdfEvidenceViewer, type BackRoomPdfSelection } from "@/features/pdf-viewer/BackRoomPdfEvidenceViewer";
import type { ResolvePdf } from "@/features/pdf-viewer/PdfEvidenceViewer";
import type { PrecheckDocuments } from "./precheckApi";
import { PrecheckBadge, PrecheckSummary, useSearchPrecheck } from "./SearchPrecheck";
import { searchWithAnswer, type SearchAnswerResponse } from "./answerApi";
import { AnswerContextNotice, DocumentAnswerSummary } from "./EvidenceAnswerPanel";

interface SearchPanelProps {
  actionItem?: ActionItem;
  /** InternalPdfSearchPanel supplies the existing authorized file adapter. */
  resolvePdf?: ResolvePdf;
  precheck?: PrecheckDocuments;
  /** Opt-in: use POST /search/answer (same Top5 + optional AI reference answer). Default: POST /search only. */
  answer?: boolean;
}

export function SearchPanel({ actionItem, resolvePdf, precheck, answer }: SearchPanelProps) {
  const ctx = useBackRoomContext();
  // Reset search and viewer on identity/authorization/status changes, including A→B→A.
  const scope = JSON.stringify([ctx.audit_session_id, ctx.action_item_id, ctx.actor, actionItem?.status, actionItem?.product_code, actionItem?.lot_code, actionItem?.change_number]);
  return <ItemSearch key={scope} actionItem={actionItem} resolvePdf={resolvePdf} precheck={precheck} answer={answer} />;
}

function ItemSearch({ actionItem, resolvePdf, precheck, answer: answerMode }: SearchPanelProps) {
  const ctx = useBackRoomContext();
  const allowed = !!ctx.action_item_id && actionItem?.id === ctx.action_item_id && actionItem.audit_session_id === ctx.audit_session_id
    && (actionItem.status === "ASSIGNED" || actionItem.status === "COLLECTING");
  const [query, setQuery] = useState("");
  const [hits, setHits] = useState<SearchHit[]>([]);
  const [phase, setPhase] = useState<"idle" | "loading" | "done" | "error">("idle");
  const [error, setError] = useState("");
  const controller = useRef<AbortController | null>(null);
  const [notice, setNotice] = useState("");
  const [pdfSelection, setPdfSelection] = useState<BackRoomPdfSelection | null>(null);
  const [resultRevision, setResultRevision] = useState(0);
  const [answer, setAnswer] = useState<SearchAnswerResponse | null>(null);
  const check = useSearchPrecheck(ctx.action_item_id, hits.map((hit) => hit.document), resultRevision, precheck);
  const generation = useRef(0);
  useEffect(() => () => { generation.current += 1; controller.current?.abort(); }, []);

  async function search(event: FormEvent) {
    event.preventDefault();
    if (!allowed || !query.trim() || phase === "loading") return;
    const request = ++generation.current;
    controller.current?.abort();
    const pending = new AbortController();
    controller.current = pending;
    setError("");
    // A new search invalidates the old PDF immediately, including during loading/error.
    setPdfSelection(null);
    setPhase("loading");
    setHits([]);
    setAnswer(null);
    setNotice("");
    try {
      const req = { audit_session_id: ctx.audit_session_id, action_item_id: ctx.action_item_id!, query_text: query.trim(), top_k: 5 };
      const answered = answerMode ? await searchWithAnswer(req, ctx.actor, pending.signal) : null;
      const results = answered ? answered.hits : await searchDocuments(req, ctx.actor, pending.signal);
      if (request !== generation.current || pending.signal.aborted) return;
      setHits(results);
      setAnswer(answered);
      setPhase("done");
      setResultRevision(request);
    } catch (cause) {
      if (request !== generation.current || pending.signal.aborted) return;
      setError(cause instanceof ApiError && cause.status === 401 ? "인증이 필요합니다. 사용자 설정을 확인하세요."
        : cause instanceof ApiError && cause.status === 403 ? "검색 권한이 없습니다. 선택한 사용자와 역할을 확인하세요."
        : "검색 결과를 불러오지 못했습니다. 다시 시도하세요.");
      setPhase("error");
    }
  }

  return (
    <section className="space-y-3 p-3" aria-label="문서 검색">
      <p className="text-xs text-muted">현재 Action Item의 제품·Lot 범위와 사용자 접근 권한 안에서 검색합니다.</p>
      <p className="text-xs text-muted">관련도는 표시·정렬용입니다. 후보 전달은 증빙 등록·적격성 판정·QA 승인·공개 승인이 아닙니다.</p>
      <p className="text-xs text-muted">미리 검사는 참고용 검사이며 최종 승인 결과가 아닙니다. 필수 증빙 묶음 판정은 제외되며, 최종 검증은 증빙 제출 시 수행합니다.</p>
      {!allowed && <p role="status" className="text-sm text-muted">{ctx.action_item_id ? "ASSIGNED 또는 COLLECTING 상태에서만 검색할 수 있습니다." : "왼쪽에서 Action Item을 고르세요."}</p>}
      {USE_MOCK && <p className="text-xs text-muted">현재 다른 패널은 MOCK 모드입니다. 실제 검색부터 증빙 등록까지 사용하려면 ?api=real로 여세요.</p>}
      <p className="text-xs text-muted">제품: {actionItem?.product_code ?? "제한 없음"} · Lot: {actionItem?.lot_code ?? "제한 없음"}</p>
      <form onSubmit={search} className="flex gap-2">
        <input aria-label="검색어" className="min-w-0 flex-1 rounded-md border border-line p-2 text-sm" value={query} disabled={!allowed} onChange={(e) => setQuery(e.target.value)} />
        <Button type="submit" disabled={!allowed || !query.trim() || phase === "loading"}>{phase === "loading" ? "검색 중…" : "검색"}</Button>
      </form>
      {phase === "error" && <p role="alert">{error}</p>}
      {phase === "done" && <p role="status" className="text-xs text-muted">{hits.length ? `${hits.length}건 · 문서 버전별 최대 5건` : "검색 결과가 없습니다."}</p>}
      <p role="status" className="text-xs text-muted">{notice}</p>
      <PrecheckSummary check={check} />
      {phase === "done" && <AnswerContextNotice answer={answer} />}
      <ul className="space-y-2">
        {hits.map((hit) => {
          const sent = ctx.candidates.some((c) => sameDocRef(c.document, hit.document));
          return (
            <li key={JSON.stringify(hit.document)} className="space-y-2 rounded-md border border-line p-3">
              <h3 className="text-sm font-semibold">{hit.title}</h3>
              <p className="text-xs text-muted">문서 {hit.document.document_id} · 버전 {hit.document.version} · 페이지: {hit.page} · 관련도: {hit.relevance_score.toFixed(2)}</p>
              <p className="whitespace-pre-wrap text-sm">원문 snippet: {hit.snippet}</p>
              <DocumentAnswerSummary answer={answer} document={hit.document} onOpenCitation={(c) => allowed && setPdfSelection({
                actionItemId: ctx.action_item_id!, evidence: { document: c.document, title: c.title, page: c.page } })} />
              <PrecheckBadge check={check} document={hit.document} />
              <Button type="button" size="sm" variant="outline" disabled={!allowed}
                aria-pressed={!!pdfSelection && sameDocRef(pdfSelection.evidence.document, hit.document)}
                onClick={() => setPdfSelection({ actionItemId: ctx.action_item_id!, evidence: {
                  document: hit.document, title: hit.title, page: hit.page,
                } })}>PDF 열람</Button>
              <Button type="button" size="sm" disabled={!allowed || sent} onClick={() => {
                if (!allowed || ctx.candidates.some((c) => sameDocRef(c.document, hit.document))) return;
                const candidate: EvidenceCandidate = { document: hit.document, title: hit.title, relevance_score: hit.relevance_score };
                setNotice(ctx.addCandidate(candidate) ? "후보로 전달했습니다. 증빙 등록은 증빙 패널에서 별도로 진행하세요." : "이미 전달했거나 현재 Action Item에 추가할 수 없습니다.");
              }}>{sent ? "보냄" : "후보로 보내기"}</Button>
            </li>
          );
        })}
      </ul>
      <BackRoomPdfEvidenceViewer selection={pdfSelection} resolvePdf={resolvePdf} />
    </section>
  );
}
