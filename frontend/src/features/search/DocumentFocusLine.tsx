// (PROPOSED, backup/gpt-document-focus-v3) 문서별 근거 요약 — 카드 아래: ① 요청에 대한 요약 1개 ② 그 요약을 뒷받침하는
// 실제 소제목 출처 목록(복수 허용, 누르면 그 페이지로 PDF). 담당: 최윤지.
// 출처는 모델이 고른 것이 아니라 서버가 근거 줄의 실제 위치로 정한 것입니다. 근거 원문(인용)·내부 상태 코드는 표시하지 않습니다.
// 검증을 통과하지 못하면 요약·출처를 만들어 보여 주지 않고 확인 불가 상태 한 줄만 표시합니다.
import type { DocumentFocus, FocusSource } from "./autoSearchApi";

const HEADER = "문서 머리말";

const STATUS_TEXT: Record<Exclude<DocumentFocus["status"], "ANSWERED">, string> = {
  NO_EVIDENCE: "이 문서에서 요청에 답하는 근거를 찾지 못했습니다.",
  UNVERIFIED: "근거 확인에 실패해 요약을 표시하지 않습니다.",
  UNAVAILABLE: "지금은 이 문서의 요약을 만들 수 없습니다.",
};

/** v3 서버는 sources를, 이전 서버는 section_path·page 하나를 보냄 */
const sourcesOf = (f: DocumentFocus): FocusSource[] =>
  f.sources && f.sources.length ? f.sources : [{ section_path: f.section_path, page: f.page! }];

export function DocumentFocusLine({ focus, onOpen }: { focus: DocumentFocus; onOpen: (page: number) => void }) {
  if (focus.status !== "ANSWERED") {
    return (
      <p role="status" data-testid="document-focus" data-status={focus.status} className="text-xs text-muted">
        {STATUS_TEXT[focus.status]}
      </p>
    );
  }
  const sources = sourcesOf(focus);
  return (
    <div data-testid="document-focus" data-status="ANSWERED" className="space-y-1 rounded-md bg-navy-soft px-2 py-1.5 text-xs">
      <p className="text-sm">{focus.answer_scope === "PARTIAL" ? "요약(일부 답변)" : "요약"}: {focus.summary}</p>
      <p className="text-muted">
        소제목 출처:{" "}
        {sources.map((s, i) => {
          const name = s.section_path ?? HEADER;
          return (
            <span key={`${name}-${s.page}`}>
              {i > 0 && " · "}
              <button type="button" className="font-medium text-ink underline underline-offset-2" onClick={() => onOpen(s.page)}
                aria-label={`소제목 출처 ${name} — 원문 ${s.page}페이지 열기`}>{name} (p.{s.page})</button>
            </span>
          );
        })}
      </p>
    </div>
  );
}
