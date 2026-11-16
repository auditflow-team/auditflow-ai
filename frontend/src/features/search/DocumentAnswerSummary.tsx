import type { DocRef } from '@/shared/contracts';
import type { AnswerCitation, SearchAnswerResponse } from './answerApi';
import { documentAnswer, exactDocument } from './documentAnswer';

export function DocumentAnswerSummary({ answer, document, onOpenCitation }: {
  answer: SearchAnswerResponse | null; document: DocRef; onOpenCitation: (citation: AnswerCitation) => void;
}) {
  const sentences = documentAnswer(answer, document);
  if (!sentences.length) return null;
  const sources = [...new Map(sentences.flatMap((s) => s.citations).map((c) => [JSON.stringify([c.page, c.section_path]), c])).values()];
  const title = answer!.hits.find((hit) => exactDocument(hit.document, document))!.title;
  return <div aria-label="문서별 요약" data-document-id={document.document_id} className="space-y-1 border-t border-line pt-2">
    <details className="group text-sm">
      <summary className="flex cursor-pointer items-start gap-2">
        <span className="min-w-0 flex-1 truncate group-open:whitespace-normal group-open:overflow-visible group-open:break-words">요약: {sentences[0].text}</span>
        <span className="shrink-0 text-xs text-muted">전체 보기{sentences.length > 1 ? ` (${sentences.length}문장)` : ''}</span>
      </summary>
      {sentences.length > 1 && <ul className="list-disc space-y-1 pl-5 pt-1">{sentences.slice(1).map((s) => <li key={s.text}>{s.text}</li>)}</ul>}
    </details>
    <p className="flex flex-wrap items-baseline gap-x-1 text-xs text-muted" data-testid="citation-source">
      <span>출처:</span>{' '}
      {/* 페이지 · 검증된 citation의 실제 소제목(section_path) 그대로. 소제목이 없으면(null, 문서 머리말 영역) 페이지만 표시하고 채우지 않음 */}
      {sources.map((c, i) => <span key={JSON.stringify([c.page, c.section_path])}>{i > 0 && ' / '}
        <button type="button" className="underline underline-offset-2" title={`문서 ${document.document_id} · ${document.version}`}
          aria-label={`근거 열기: ${title} ${c.page}페이지${c.section_path ? ` ${c.section_path}` : ''}`}
          onClick={() => onOpenCitation(c)}>{c.page}페이지{c.section_path ? ` · ${c.section_path}` : ''}</button>
      </span>)}
    </p>
  </div>;
}
