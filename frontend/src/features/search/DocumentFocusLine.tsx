// (PROPOSED, backup/gpt-document-focus) 문서별 소제목·근거 요약 한 줄. 담당: 최윤지.
// EVIDENCE_ANSWER 자동 검색에서 Top 5 카드 아래에 붙습니다. 참고용 요약이며 증빙 적격성·제출·승인 판단이 아닙니다.
// 요약·인용·페이지는 서버 검증(소제목 존재·인용 원문 일치·숫자/코드 보존)을 통과한 ANSWERED일 때만 옵니다.
import type { DocumentFocus } from "./autoSearchApi";
import { Button } from "@/shared/ui/button";

const HEADER = "소제목 없음(문서 머리말)";

const STATUS_TEXT: Record<Exclude<DocumentFocus["status"], "ANSWERED">, string> = {
  NO_EVIDENCE: "이 문서에서 요청과 관련된 소제목을 찾지 못했습니다. 원문을 직접 확인하세요.",
  UNVERIFIED: "요약이 원문 검증을 통과하지 못해 표시하지 않습니다. 원문을 직접 확인하세요.",
  UNAVAILABLE: "지금은 이 문서의 요약을 만들 수 없습니다.",
};

export function DocumentFocusLine({ focus, onOpen }: { focus: DocumentFocus; onOpen: (page: number) => void }) {
  if (focus.status !== "ANSWERED") {
    return (
      <p role="status" data-testid="document-focus" data-status={focus.status} className="text-xs text-muted">
        {STATUS_TEXT[focus.status]}
      </p>
    );
  }
  const page = focus.page!;
  return (
    <div data-testid="document-focus" data-status="ANSWERED" className="space-y-1 rounded-md bg-navy-soft px-2 py-1.5 text-xs">
      <p className="text-muted">
        관련 소제목: <span className="font-medium text-ink">{focus.section_path ?? HEADER}</span> · {page}페이지
        <span className="ml-2">(참고 요약 — 판단 아님)</span>
      </p>
      <p className="text-sm">{focus.summary}</p>
      <details>
        <summary>인용 원문 보기</summary>
        <p className="whitespace-pre-wrap pt-1">원문: {focus.evidence_quote}</p>
      </details>
      <Button type="button" size="sm" variant="outline" onClick={() => onOpen(page)}
        aria-label={`원문 ${page}페이지 열기`}>원문 {page}페이지 열기</Button>
    </div>
  );
}
