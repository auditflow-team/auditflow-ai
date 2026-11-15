// (PROPOSED, backup/gpt-document-focus) 문서별 근거 요약 — 카드 아래 두 항목만: ① 소제목 출처 1개 ② 요약 1개. 담당: 최윤지.
// 소제목은 모델이 고른 것이 아니라 서버가 근거 줄의 실제 위치로 정한 것입니다. 근거 원문(인용)은 표시하지 않습니다.
// 소제목 출처를 누르면 근거가 있는 페이지로 PDF가 열립니다. 검증을 통과하지 못하면 소제목·요약을 만들어 보여 주지 않습니다.
import type { DocumentFocus } from "./autoSearchApi";

const HEADER = "문서 머리말";

const STATUS_TEXT: Record<Exclude<DocumentFocus["status"], "ANSWERED">, string> = {
  NO_EVIDENCE: "이 문서에서 요청에 답하는 근거를 찾지 못했습니다.",
  UNVERIFIED: "근거 확인에 실패해 요약을 표시하지 않습니다.",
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
  const section = focus.section_path ?? HEADER;
  return (
    <div data-testid="document-focus" data-status="ANSWERED" className="space-y-1 rounded-md bg-navy-soft px-2 py-1.5 text-xs">
      <p className="text-muted">
        소제목 출처:{" "}
        <button type="button" className="font-medium text-ink underline underline-offset-2" onClick={() => onOpen(page)}
          aria-label={`소제목 출처 ${section} — 원문 ${page}페이지 열기`}>{section}</button>
      </p>
      <p className="text-sm">{focus.answer_scope === "PARTIAL" ? "요약(일부 답변)" : "요약"}: {focus.summary}</p>
    </div>
  );
}
