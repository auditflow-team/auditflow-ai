import { useEffect, useRef, useState, type FormEvent } from "react";
import type { ActionItem, EvidenceCandidate } from "@/shared/contracts";
import { sameDocRef, useBackRoomContext } from "@/features/back-room-frame/BackRoomContext";
import { listMockSearchResults } from "@/features/evidence/api";
import { Button } from "@/shared/ui/button";
import { BackRoomPdfEvidenceViewer, type BackRoomPdfSelection } from "@/features/pdf-viewer/BackRoomPdfEvidenceViewer";
import type { ResolvePdf } from "@/features/pdf-viewer/PdfEvidenceViewer";
import type { PrecheckDocuments } from "./precheckApi";
import { PrecheckBadge, PrecheckSummary, useSearchPrecheck } from "./SearchPrecheck";

// Existing mock results have no extracted page/snippet. Never manufacture source text.
interface MockHit extends EvidenceCandidate {
  page?: number;
  snippet?: string;
}

interface SearchPanelProps {
  actionItem?: ActionItem;
  /** File owner supplies an authorized adapter; absent until the API/ACL is agreed. */
  resolvePdf?: ResolvePdf;
  precheck?: PrecheckDocuments;
}

export function SearchPanel({ actionItem, resolvePdf, precheck }: SearchPanelProps) {
  const ctx = useBackRoomContext();
  // Reset search and viewer on identity/authorization/status changes, including A→B→A.
  const scope = JSON.stringify([ctx.audit_session_id, ctx.action_item_id, ctx.actor, actionItem?.status]);
  return <ItemSearch key={scope} actionItem={actionItem} resolvePdf={resolvePdf} precheck={precheck} />;
}

function ItemSearch({ actionItem, resolvePdf, precheck }: SearchPanelProps) {
  const ctx = useBackRoomContext();
  const allowed = !!ctx.action_item_id && actionItem?.id === ctx.action_item_id
    && (actionItem.status === "ASSIGNED" || actionItem.status === "COLLECTING");
  const [query, setQuery] = useState("");
  const [hits, setHits] = useState<MockHit[]>([]);
  const [phase, setPhase] = useState<"idle" | "loading" | "done" | "error">("idle");
  const [notice, setNotice] = useState("");
  const [pdfSelection, setPdfSelection] = useState<BackRoomPdfSelection | null>(null);
  const [resultRevision, setResultRevision] = useState(0);
  const check = useSearchPrecheck(ctx.action_item_id, hits.map((hit) => hit.document), resultRevision, precheck);
  const generation = useRef(0);
  useEffect(() => () => { generation.current += 1; }, []);

  async function search(event: FormEvent) {
    event.preventDefault();
    if (!allowed || !query.trim() || phase === "loading") return;
    const request = ++generation.current;
    // A new search invalidates the old PDF immediately, including during loading/error.
    setPdfSelection(null);
    setPhase("loading");
    setHits([]);
    setNotice("");
    try {
      // Mock only: never call the search endpoint before the ACL policy is agreed.
      const results: MockHit[] = await listMockSearchResults(ctx.action_item_id!);
      if (request !== generation.current) return;
      const text = query.trim().toLocaleLowerCase();
      const unique = results.filter((hit, index, all) =>
        all.findIndex((other) => sameDocRef(other.document, hit.document)) === index);
      setHits(unique.filter((hit) => `${hit.title} ${hit.snippet ?? ""}`.toLocaleLowerCase().includes(text))
        .sort((a, b) => b.relevance_score - a.relevance_score).slice(0, 5));
      setPhase("done");
      setResultRevision(request);
    } catch {
      if (request === generation.current) setPhase("error");
    }
  }

  return (
    <section className="space-y-3 p-3" aria-label="문서 검색">
      <p className="text-xs text-muted">MOCK · 현재 Action Item의 가상 목록에서 제목·snippet을 검색합니다. 실제 사용자 접근 권한을 검증한 결과가 아닙니다. 실제 검색 API는 연결하지 않았습니다.</p>
      <p className="text-xs text-muted">관련도는 표시·정렬용입니다. 후보 전달은 증빙 등록·적격성 판정·QA 승인·공개 승인이 아닙니다.</p>
      <p className="text-xs text-muted">미리 검사는 참고용 검사이며 최종 승인 결과가 아닙니다. 필수 증빙 묶음 판정은 제외되며, 최종 검증은 증빙 제출 시 수행합니다.</p>
      {!allowed && <p role="status" className="text-sm text-muted">{ctx.action_item_id ? "ASSIGNED 또는 COLLECTING 상태에서만 검색할 수 있습니다." : "왼쪽에서 Action Item을 고르세요."}</p>}
      <form onSubmit={search} className="flex gap-2">
        <input aria-label="검색어" className="min-w-0 flex-1 rounded-md border border-line p-2 text-sm" value={query} disabled={!allowed} onChange={(e) => setQuery(e.target.value)} />
        <Button type="submit" disabled={!allowed || !query.trim() || phase === "loading"}>{phase === "loading" ? "검색 중…" : "Mock 검색"}</Button>
      </form>
      {phase === "error" && <p role="alert">Mock 검색 결과를 불러오지 못했습니다. 다시 시도하세요.</p>}
      {phase === "done" && <p role="status" className="text-xs text-muted">{hits.length ? `${hits.length}건 · 문서 버전별 최대 5건` : "검색 결과가 없습니다."}</p>}
      <p role="status" className="text-xs text-muted">{notice}</p>
      <PrecheckSummary check={check} />
      <ul className="space-y-2">
        {hits.map((hit) => {
          const sent = ctx.candidates.some((c) => sameDocRef(c.document, hit.document));
          return (
            <li key={JSON.stringify(hit.document)} className="space-y-2 rounded-md border border-line p-3">
              <h3 className="text-sm font-semibold">{hit.title}</h3>
              <p className="text-xs text-muted">버전 {hit.document.version} · 페이지: {hit.page ?? "Mock 미제공"} · 관련도: {hit.relevance_score.toFixed(2)}</p>
              <p className="whitespace-pre-wrap text-sm">원문 snippet: {hit.snippet ?? "Mock 미제공 (원문 추출 데이터 없음)"}</p>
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
