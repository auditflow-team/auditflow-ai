import type { AnswerCitation, SearchAnswerResponse } from "./answerApi";
import type { AutoSearchResponse } from "./autoSearchApi";
import { Button } from "@/shared/ui/button";

/** "AI 참고 답변" for EVIDENCE_ANSWER only. Renders nothing for DOCUMENT_SEARCH. Never a judgment or approval.
 *  Accepts POST /search/answer and POST /action-items/{id}/auto-search responses (the latter also shows the stored
 *  request sentence the server searched with, and non-blocking gate warnings). */
export function EvidenceAnswerPanel({ answer, onOpenCitation }: {
  answer: SearchAnswerResponse | AutoSearchResponse | null;
  onOpenCitation: (citation: AnswerCitation) => void;
}) {
  if (!answer || answer.route !== "EVIDENCE_ANSWER") return null;
  const byId = new Map(answer.citations.map((c) => [c.citation_id, c]));
  const auto = "query_source" in answer && answer.query_source === "REQUEST_TEXT" ? answer : null;
  return (
    <section aria-label="AI 참고 답변" className="space-y-2 rounded-md border border-line p-3">
      <h3 className="text-sm font-semibold">AI 참고 답변</h3>
      <p className="text-xs text-muted">{answer.notice}</p>
      <p className="text-xs text-muted">아래 검색 결과 Top 5 문서의 원문만 근거로 썼습니다. 증빙 적격성·승인·제출 가능 여부 판단이 아닙니다.</p>
      {auto && <p className="text-xs text-muted" data-testid="auto-search-query">검색에 쓴 요청 문장: {auto.request_text}</p>}
      {auto && auto.gate_warnings.length > 0 && (
        <ul aria-label="요청 문장 확인 필요" className="list-disc pl-4 text-xs text-muted">
          {auto.gate_warnings.map((w, i) => <li key={i}>{w.message}</li>)}
        </ul>
      )}
      {answer.answer_status === "ANSWERED" && <>
        <ul className="space-y-2">
          {answer.claims.map((claim, i) => {
            const c = byId.get(claim.citation_id)!;
            return (
              <li key={i} className="space-y-1 text-sm">
                <p>{claim.statement}</p>
                <p className="text-xs text-muted" data-testid="citation-source">
                  출처: {c.title} · 문서 {c.document.document_id} · 버전 {c.document.version} · {c.page}페이지 · 소제목: {c.section_path ?? "소제목 없음(문서 머리말)"}
                </p>
                <Button type="button" size="sm" variant="outline" onClick={() => onOpenCitation(c)}
                  aria-label={`근거 열기: ${c.title} ${c.page}페이지`}>근거: {c.title} · {c.page}페이지</Button>
              </li>
            );
          })}
        </ul>
        <details className="text-xs">
          <summary>인용 원문 보기 ({answer.citations.length}건)</summary>
          <ul className="space-y-1 pt-1">
            {answer.citations.map((c) => (
              <li key={c.citation_id}>
                <span className="text-muted">[{c.citation_id}] {c.title} · {c.page}페이지{c.section_path ? ` · ${c.section_path}` : ""}</span>
                <p className="whitespace-pre-wrap">원문: {c.quote}</p>
              </li>
            ))}
          </ul>
        </details>
      </>}
      {answer.answer_status === "NO_EVIDENCE" && <p role="status" className="text-sm">
        검색된 문서 원문에서 답을 확인할 수 있는 근거를 찾지 못해 답변을 만들지 않았습니다. 아래 문서 원문을 직접 확인하세요.</p>}
      {answer.answer_status === "UNAVAILABLE" && <p role="status" className="text-sm">
        지금은 AI 참고 답변을 만들 수 없습니다. 검색 결과는 정상적으로 표시됩니다.</p>}
    </section>
  );
}
