// 관련 문서 Top 5 — 바로 보기·바로 제출 (담당: 유수환, 2026-11-12 화면 결정).
//
//   Action Item 클릭 ─▶ Top 5 자동 검색 (검색어 입력·복사 없음)
//   문서마다  [PDF 열기] ─▶ 그 문서 바로 아래에 PDF
//            [제출]     ─▶ 증빙 선택 + 제출(규칙 검증)을 한 번에 ─▶ 통과하면 책임자 검토 대기
//
// Top 5 검색 (2026-11-14 변경, 최윤지 — ADR-017 request_text v3 연결):
//   실제 API ─▶ 항상 POST /action-items/{id}/auto-search (서버가 저장된 request_text·범위로 B0 Top 5)
//   request_text가 없어서만 막히면(409 AUTO_SEARCH_BLOCKED, findings = REQUEST_TEXT_MISSING뿐) ─▶ 기존 /search(제목 + 변경번호/Lot)로 대체하고 화면에 알림
//   다른 검증 게이트 차단(범위 칸 형식·증빙 유형·request_text와 범위 불일치 등)·ACL(403)·상태(409) ─▶ 대체 검색 없이 기존 오류 표시
//     (/search는 검증 게이트를 다시 보지 않으므로 대체하면 게이트를 우회하게 됨)
//   MOCK ─▶ 기존 동작 그대로
// AI 참고 답변 (2026-11-13, 기본 꺼짐): 패널 표시만 VITE_EVIDENCE_ANSWER=true가 정합니다 (Top 5 검색 경로와 무관).
//   답변은 참고용 — 제출·검증·승인 판단에 쓰지 않습니다.
//
// 검색·미리 검사·PDF 열람·증빙 API는 각 담당자 것을 **호출만** 합니다 (파일 수정 없음):
//   검색 searchDocuments · 자동 검색 autoSearch · 답변 EvidenceAnswerPanel
//   미리 검사 createPrecheck/useSearchPrecheck · PDF createInternalPdfResolver (최윤지)
//   증빙 selectEvidence → submitEvidence (신예림). 판정은 모두 서버가 합니다 — 검색 순위·미리 검사는 참고용.
import { useEffect, useMemo, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import type { ActionItem, DocRef, SearchHit } from "@/shared/contracts";
import { ApiError } from "@/shared/api/client";
import { Button } from "@/shared/ui/button";
import { USE_MOCK } from "@/mocks";
import { sameDocRef, useBackRoomContext } from "@/features/back-room-frame/BackRoomContext";
import { searchDocuments } from "@/features/search/searchApi";
import { autoSearch } from "@/features/search/autoSearchApi";
import { EVIDENCE_ANSWER_UI, type SearchAnswerResponse } from "@/features/search/answerApi";
import { EvidenceAnswerPanel } from "@/features/search/EvidenceAnswerPanel";
import { createPrecheck } from "@/features/search/precheckApi";
import { PrecheckBadge, useSearchPrecheck } from "@/features/search/SearchPrecheck";
import { createInternalPdfResolver } from "@/features/pdf-viewer/internalPdfApi";
import type { ResolvePdf } from "@/features/pdf-viewer/PdfEvidenceViewer";
import * as evidenceApi from "@/features/evidence/api";
import { suggestedQuery } from "./logic";

const EDITABLE = new Set(["ASSIGNED", "COLLECTING"]);

/** 원문 snippet은 첫 줄(문서 번호·버전)만 — 본문 조각은 PDF로 봅니다 */
export const firstLine = (snippet: string) => snippet.split(/\r?\n/).map((l) => l.trim()).find(Boolean) ?? "";

/** 자동 검색을 검증 게이트가 막은 경우 (contracts §5-K, 409 AUTO_SEARCH_BLOCKED) */
export const isAutoSearchBlocked = (e: unknown): e is ApiError =>
  e instanceof ApiError && e.status === 409 && e.details.reason === "AUTO_SEARCH_BLOCKED";

const blockingFindings = (e: ApiError) =>
  (Array.isArray(e.details.findings) ? e.details.findings : []) as { code?: unknown; message?: unknown }[];

/** 대체 검색(/search)을 허용하는 유일한 경우: 차단 사유가 request_text 없음(REQUEST_TEXT_MISSING)뿐 */
export const isRequestTextMissingOnly = (e: unknown) =>
  isAutoSearchBlocked(e) && blockingFindings(e).length > 0 && blockingFindings(e).every((f) => f?.code === "REQUEST_TEXT_MISSING");

type OpenPdf = { document: DocRef; page: number };

export function QuickTop5({ item }: { item: ActionItem }) {
  const ctx = useBackRoomContext();
  const qc = useQueryClient();
  const { actor_id, role, department_code } = ctx.actor;
  const isOwner = role === "ASSIGNEE" && actor_id === item.assignee_id;
  const editable = EDITABLE.has(item.status);

  const [hits, setHits] = useState<SearchHit[]>([]);
  const [phase, setPhase] = useState<"loading" | "done" | "error">("loading");
  const [revision, setRevision] = useState(0);
  const [openPdf, setOpenPdf] = useState<OpenPdf | null>(null);
  const [answer, setAnswer] = useState<SearchAnswerResponse | null>(null);
  const [fallback, setFallback] = useState(false);
  const [busy, setBusy] = useState<DocRef | null>(null);
  const [notice, setNotice] = useState<{ tone: "ok" | "bad"; text: string } | null>(null);
  const [submitted, setSubmitted] = useState<DocRef[]>([]);

  const precheck = useMemo(
    () => (USE_MOCK ? undefined : createPrecheck(item.id, { actor_id, role, department_code })),
    [item.id, actor_id, role, department_code],
  );
  const resolvePdf = useMemo<ResolvePdf | null>(
    () => (USE_MOCK ? null : createInternalPdfResolver(item.id, { actor_id, role, department_code })),
    [item.id, actor_id, role, department_code],
  );
  const check = useSearchPrecheck(item.id, hits.map((h) => h.document), revision, precheck);

  // Action Item을 고르면 바로 Top 5 (실제 API: 저장된 request_text로 자동 검색, 막히면 제목 + 변경번호/Lot로 대체)
  useEffect(() => {
    const controller = new AbortController();
    setPhase("loading");
    setHits([]);
    setAnswer(null);
    setFallback(false);
    const plainSearch = () =>
      searchDocuments(
        { audit_session_id: item.audit_session_id, action_item_id: item.id, query_text: suggestedQuery(item), top_k: 5 },
        ctx.actor,
        controller.signal,
      );
    void (async () => {
      try {
        let found: SearchHit[];
        let answered: SearchAnswerResponse | null = null;
        let usedFallback = false;
        if (USE_MOCK) {
          found = (await evidenceApi.listMockSearchResults(item.id)).map((r, i) => ({
            document: r.document, title: r.title, snippet: `${r.doc_key} | ${r.document.version}`, page: 1, relevance_score: r.relevance_score, rank: i + 1,
          }));
        } else {
          try {
            const auto = await autoSearch(item.id, item.audit_session_id, ctx.actor, controller.signal);
            found = auto.hits;
            if (EVIDENCE_ANSWER_UI) answered = auto; // 답변 패널은 UI 플래그가 켜졌을 때만
          } catch (e) {
            if (!isRequestTextMissingOnly(e)) throw e; // 다른 차단·오류는 대체 검색으로 숨기지 않음
            found = await plainSearch(); // request_text 없음 → 답변 없이 기존 Top 5 (대체 검색 — 화면에 알림)
            usedFallback = true;
          }
        }
        if (controller.signal.aborted) return;
        setHits(found.slice(0, 5));
        setAnswer(answered);
        setFallback(usedFallback);
        setPhase("done");
        setRevision((r) => r + 1);
      } catch {
        if (!controller.signal.aborted) setPhase("error");
      }
    })();
    return () => controller.abort();
    // 같은 건이면 한 번만 검색 (역할을 바꾸면 페이지가 새로 그려져 다시 검색, #134)
  }, [item.id]); // eslint-disable-line

  /** 한 번에: (아직 안 골랐으면) 증빙 선택 → 최신 row_version으로 제출(검증). 결과는 서버 판정 그대로 */
  async function submit(hit: SearchHit) {
    if (!isOwner || !editable || busy) return;
    setBusy(hit.document);
    setNotice(null);
    try {
      let status = await evidenceApi.getEvidence(item.id);
      const already = status.selections.some((s) => s.status !== "EXCLUDED" && sameDocRef(s.document, hit.document));
      if (!already) {
        await evidenceApi.selectEvidence(item.id, hit.document, ctx.actor);
        status = await evidenceApi.getEvidence(item.id);
      }
      const result = await evidenceApi.submitEvidence(item.id, status.row_version, ctx.actor);
      setSubmitted((list) => [...list, hit.document]);
      setNotice(
        result.validation.passed
          ? { tone: "ok", text: `제출했습니다 — 규칙 검증 통과, 책임자 검토 대기입니다.` }
          : { tone: "bad", text: `제출했지만 규칙 검증에서 막혔습니다 (${result.created_tickets.length + result.reopened_tickets.length}건). 왼쪽 Error 탭에서 확인하세요.` },
      );
    } catch (e) {
      setNotice({ tone: "bad", text: e instanceof ApiError ? `제출하지 못했습니다: ${e.message}${e.code ? ` (${e.code})` : ""}` : "제출하지 못했습니다. 다시 시도하세요." });
    } finally {
      setBusy(null);
      // 목록·상태·오류 화면을 서버 값으로 다시
      for (const key of ["action-items", "evidence", "notification-events", "notification-items"]) void qc.invalidateQueries({ queryKey: [key] });
    }
  }

  return (
    <section aria-label="관련 문서 Top 5" className="space-y-2 p-3">
      {phase === "loading" && <p role="status" className="text-sm text-muted">관련 문서를 찾는 중…</p>}
      {phase === "error" && <p role="alert" className="text-sm text-bad">관련 문서를 불러오지 못했습니다.</p>}
      {phase === "done" && fallback && (
        <p role="status" data-testid="top5-fallback" className="text-xs text-muted">
          요청 문장이 없어 제목으로 대체 검색한 결과입니다.
        </p>
      )}
      {phase === "done" && !hits.length && <p role="status" className="text-sm text-muted">관련 문서를 찾지 못했습니다.</p>}
      {phase === "done" && (
        <EvidenceAnswerPanel answer={answer} onOpenCitation={(c) => setOpenPdf({ document: c.document, page: c.page })} />
      )}
      {notice && <p role="status" className={notice.tone === "ok" ? "rounded-md bg-ok-soft px-2 py-1.5 text-sm text-ok" : "rounded-md bg-bad-soft px-2 py-1.5 text-sm text-bad"}>{notice.text}</p>}
      <ul className="space-y-2">
        {hits.map((hit) => {
          const isOpen = !!openPdf && sameDocRef(openPdf.document, hit.document);
          const done = submitted.some((d) => sameDocRef(d, hit.document));
          return (
            <li key={JSON.stringify(hit.document)} className="space-y-1.5 rounded-lg border border-line p-3">
              <h3 className="text-sm font-semibold">{hit.title}</h3>
              <p className="text-xs text-muted">버전 {hit.document.version} · 페이지 {hit.page} · 관련도 {hit.relevance_score.toFixed(2)}</p>
              <p className="text-xs">{firstLine(hit.snippet)}</p>
              <PrecheckBadge check={check} document={hit.document} />
              <div className="flex gap-2 pt-1">
                <Button size="sm" variant="outline" aria-expanded={isOpen} onClick={() => setOpenPdf(isOpen ? null : { document: hit.document, page: hit.page })}>
                  {isOpen ? "PDF 닫기" : "PDF 열기"}
                </Button>
                {isOwner && (
                  <Button size="sm" disabled={!editable || !!busy || done} onClick={() => void submit(hit)}>
                    {done ? "제출함" : busy && sameDocRef(busy, hit.document) ? "제출 중…" : "제출"}
                  </Button>
                )}
              </div>
              {isOpen && <InlinePdf document={hit.document} page={openPdf?.page ?? hit.page} resolvePdf={resolvePdf} />}
            </li>
          );
        })}
      </ul>
    </section>
  );
}

/** 그 문서 바로 아래에 PDF (내부 열람 API가 권한·버전·해시를 확인한 파일만) */
function InlinePdf({ document, page, resolvePdf }: { document: DocRef; page: number; resolvePdf: ResolvePdf | null }) {
  const [state, setState] = useState<{ status: "loading" | "ready" | "fail"; url?: string; message?: string }>({ status: "loading" });
  const objectUrl = useRef<string | null>(null);
  useEffect(() => {
    if (!resolvePdf) {
      setState({ status: "fail", message: "MOCK 모드에서는 PDF를 열 수 없습니다 (실제 API에서 열림)." });
      return;
    }
    const controller = new AbortController();
    void resolvePdf(document, controller.signal).then(
      (r) => {
        if (controller.signal.aborted) return;
        if (r.status !== "allowed") return setState({ status: "fail", message: r.status === "forbidden" ? "열람 권한이 없습니다." : "PDF를 열 수 없습니다." });
        if (r.source.kind === "blob") {
          objectUrl.current = URL.createObjectURL(r.source.blob);
          return setState({ status: "ready", url: objectUrl.current });
        }
        const url = new URL(r.source.url, window.location.href);
        const safe = url.protocol === "https:" || (url.protocol === "http:" && url.origin === window.location.origin);
        setState(safe ? { status: "ready", url: url.href } : { status: "fail", message: "PDF 주소를 확인할 수 없습니다." });
      },
      () => !controller.signal.aborted && setState({ status: "fail", message: "PDF를 열 수 없습니다." }),
    );
    return () => {
      controller.abort();
      if (objectUrl.current) URL.revokeObjectURL(objectUrl.current);
      objectUrl.current = null;
    };
  }, [document, resolvePdf]);

  if (state.status === "loading") return <p role="status" className="text-xs text-muted">PDF 여는 중…</p>;
  if (state.status === "fail") return <p role="alert" className="text-xs text-bad">{state.message}</p>;
  return <iframe title="PDF 증빙" src={`${state.url}#page=${page > 0 ? page : 1}`} className="h-[560px] w-full rounded-md border border-line" />;
}
