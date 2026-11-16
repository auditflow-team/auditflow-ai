import type { DocRef } from '@/shared/contracts';
import type { AnswerCitation, SearchAnswerResponse } from './answerApi';
import type { AutoSearchResponse } from './autoSearchApi';
import { documentAnswer } from './documentAnswer';

export function DocumentAnswerSummary({ answer, document, onOpenCitation }: {
  answer: SearchAnswerResponse | null; document: DocRef; onOpenCitation: (citation: AnswerCitation) => void;
}) {
  const sentences = documentAnswer(answer, document);
  if (!sentences.length) return null;
  const sources = [...new Map(sentences.flatMap((s) => s.citations).map((c) => [JSON.stringify([c.page, c.section_path]), c])).values()];
  return <div aria-label="문서별 요약" data-document-id={document.document_id} className="space-y-1 border-t border-line pt-2">
    <details className="group text-sm">
      <summary className="flex cursor-pointer items-start gap-2">
        <span className="min-w-0 flex-1 truncate group-open:whitespace-normal group-open:overflow-visible group-open:break-words">요약: {sentences[0].text}</span>
        <span className="shrink-0 text-xs text-muted">전체 보기{sentences.length > 1 ? ` (${sentences.length}문장)` : ''}</span>
      </summary>
      {sentences.length > 1 && <ul className="list-disc space-y-1 pl-5 pt-1">{sentences.slice(1).map((s) => <li key={s.text}>{s.text}</li>)}</ul>}
    </details>
    <p className="flex flex-wrap items-baseline gap-x-1 text-xs text-muted" data-testid="citation-source">
      <span>출처: {sources[0].title} · {document.version} ·</span>
      {sources.map((c, i) => <span key={JSON.stringify([c.page, c.section_path])}>{i > 0 && ' / '}
        <button type="button" className="underline underline-offset-2" title={`문서 ${document.document_id} · ${document.version}`}
          aria-label={`근거 열기: ${c.title} ${c.page}페이지${c.section_path ? ` ${c.section_path}` : ''}`}
          onClick={() => onOpenCitation(c)}>{c.page}페이지 · {c.section_path ?? '소제목 없음(문서 머리말)'}</button>
      </span>)}
    </p>
  </div>;
}

export function AnswerContextNotice({ answer }: { answer: SearchAnswerResponse | AutoSearchResponse | null }) {
  if (!answer || answer.route !== 'EVIDENCE_ANSWER') return null;
  const auto = 'query_source' in answer && answer.query_source === 'REQUEST_TEXT' ? answer : null;
  return <>
    <p className="text-xs text-muted">{answer.notice}</p>
    {auto && <p className="text-xs text-muted" data-testid="auto-search-query">검색에 쓴 요청 문장: {auto.request_text}</p>}
    {auto && auto.gate_warnings.length > 0 && <ul aria-label="요청 문장 확인 필요" className="text-xs text-muted">{auto.gate_warnings.map((w, i) => <li key={i}>{w.message}</li>)}</ul>}
    {answer.answer_status === 'NO_EVIDENCE' && <p role="status" className="text-sm">검색된 문서 원문에서 답을 확인할 수 있는 근거를 찾지 못해 답변을 만들지 않았습니다. 아래 문서 원문을 직접 확인하세요.</p>}
    {answer.answer_status === 'UNAVAILABLE' && <p role="status" className="text-sm">지금은 AI 참고 답변을 만들 수 없습니다. 검색 결과는 정상적으로 표시됩니다.</p>}
  </>;
}
