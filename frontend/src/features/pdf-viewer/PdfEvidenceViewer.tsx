import { useEffect, useId, useRef, useState, type FormEvent } from "react";
import type { DocRef } from "@/shared/contracts";
import { Button } from "@/shared/ui/button";
import { sameDocRef } from "@/features/back-room-frame/BackRoomContext";
import { hasCompleteDocRef } from "./docRef";

export interface PdfEvidence {
  title: string;
  document: DocRef;
  /** 1-based physical PDF page from SearchHit.page. Unknown pages start at 1. */
  page?: number;
}

/** Only the trusted file adapter may return allowed, after server ACL/hash checks.
 * This is a local UI interface, not a proposed backend response contract. */
export type PdfAccessResult =
  | { status: "allowed"; document: DocRef; source: { kind: "blob"; blob: Blob } | { kind: "url"; url: string } }
  | { status: "unauthorized" | "forbidden" | "not-found" | "unavailable" | "conflict" | "invalid-request" | "error" };

export type ResolvePdf = (document: DocRef, signal: AbortSignal) => Promise<PdfAccessResult>;

interface Props {
  evidence: PdfEvidence | null;
  /** Change on Action Item, session or actor changes to discard all viewer state. */
  scopeKey: string;
  resolvePdf?: ResolvePdf | null;
}

function firstPage(value?: number) {
  return value && Number.isSafeInteger(value) && value > 0 ? value : 1;
}

function authorizedUrl(value: string) {
  // Do not infer a file route from a document ID, or accept executable/data URLs.
  const url = new URL(value);
  if (url.username || url.password || !(url.protocol === "https:" ||
    (url.protocol === "http:" && url.origin === window.location.origin))) throw new Error("Invalid PDF URL");
  url.hash = "";
  return url.href;
}

export function PdfEvidenceViewer({ evidence, scopeKey, resolvePdf }: Props) {
  // A→B→A remounts instead of caching/reopening a previously authorized document.
  // Removing the resolver must remove the old frame in this render, cancel its
  // request and release its Blob. Reconnecting starts closed with fresh state.
  const key = JSON.stringify([scopeKey, evidence?.document, evidence?.title, evidence?.page, !!resolvePdf]);
  return <Viewer key={key} evidence={evidence} resolvePdf={resolvePdf} />;
}

type ViewerState =
  | { status: "closed" | "loading" | "unauthorized" | "forbidden" | "not-found" | "unavailable" | "conflict" | "invalid-request" | "error" }
  | { status: "frame-loading" | "ready"; url: string };

function Viewer({ evidence, resolvePdf }: Omit<Props, "scopeKey">) {
  const heading = useId();
  const [open, setOpen] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const [state, setState] = useState<ViewerState>({ status: "closed" });
  const [redacted, setRedacted] = useState(false);
  const [page, setPage] = useState(firstPage(evidence?.page));
  const [pageText, setPageText] = useState(String(page));
  const [pageError, setPageError] = useState("");
  const trigger = useRef<HTMLButtonElement>(null);
  const nativeFrame = useRef<HTMLIFrameElement>(null);
  const completeRef = hasCompleteDocRef(evidence?.document);

  useEffect(() => {
    if (!open || !evidence || !resolvePdf || !hasCompleteDocRef(evidence.document)) return;
    const controller = new AbortController();
    let blobUrl: string | undefined;
    setState({ status: "loading" });
    const load = async () => {
      try {
        const result = await resolvePdf({ ...evidence.document }, controller.signal);
        if (controller.signal.aborted) return;
        if (result.status !== "allowed") {
          if (result.status === "forbidden" || result.status === "unauthorized") setRedacted(true);
          setState({ status: result.status });
          return;
        }
        if (!sameDocRef(result.document, evidence.document)) throw new Error("DocRef mismatch");
        let url: string;
        if (result.source.kind === "blob") {
          if (result.source.blob.type.toLowerCase() !== "application/pdf" || !result.source.blob.size) throw new Error("Not a PDF");
          blobUrl = URL.createObjectURL(result.source.blob);
          url = blobUrl;
        } else {
          url = authorizedUrl(result.source.url);
        }
        setRedacted(false);
        setState({ status: "frame-loading", url });
      } catch {
        if (!controller.signal.aborted) setState({ status: "error" });
      }
    };
    void load();
    return () => {
      controller.abort();
      if (blobUrl) URL.revokeObjectURL(blobUrl);
    };
  }, [open, attempt, evidence, resolvePdf]);

  // Native PDF plugins do not reliably raise errors (including HTTP failures).
  // Avoid an endless spinner; a retry calls the adapter for fresh authorization.
  useEffect(() => {
    if (state.status !== "loading" && state.status !== "frame-loading") return;
    const timer = window.setTimeout(() => {
      setOpen(false);
      setState({ status: "error" });
    }, 20_000);
    return () => window.clearTimeout(timer);
  }, [state.status, attempt]);

  const frame = "url" in state ? state : null;
  useEffect(() => {
    const node = nativeFrame.current;
    if (!node) return;
    const loaded = () => setState((current) => "url" in current ? { ...current, status: "ready" } : current);
    const failed = () => { setOpen(false); setState({ status: "error" }); };
    // Native listeners also handle iframe error events that React does not delegate.
    node.addEventListener("load", loaded);
    node.addEventListener("error", failed);
    return () => { node.removeEventListener("load", loaded); node.removeEventListener("error", failed); };
  }, [open, frame?.url, page]);
  const loading = state.status === "loading" || state.status === "frame-loading";
  const canRetry = state.status === "error" || state.status === "unavailable" || state.status === "conflict";
  function close() {
    setOpen(false);
    setState({ status: "closed" });
    setPage(firstPage(evidence?.page));
    setPageText(String(firstPage(evidence?.page)));
    setPageError("");
    window.requestAnimationFrame(() => trigger.current?.focus());
  }
  function goToPage(event: FormEvent) {
    event.preventDefault();
    const next = Number(pageText);
    if (!/^\d+$/.test(pageText) || !Number.isSafeInteger(next) || next < 1) {
      setPageError("페이지는 1 이상의 정수로 입력하세요.");
      return;
    }
    setPageError("");
    if (next !== page && frame) {
      setPage(next);
      setState({ status: "frame-loading", url: frame.url });
    }
  }

  return (
    <section aria-labelledby={heading} className="min-w-0 space-y-3 rounded-xl border border-line bg-surface p-3 sm:p-4">
      <h2 id={heading} className="text-sm font-semibold">PDF 증빙 열람</h2>
      {!evidence ? <p className="text-sm text-muted">검색 결과에서 열람할 문서를 선택하세요.</p> : <>
        {!redacted && <>
          <h3 className="break-words text-sm font-semibold">{evidence.title}</h3>
          <dl className="grid min-w-0 gap-1 text-xs sm:grid-cols-[auto_1fr] sm:gap-x-3">
            <dt>문서 ID</dt><dd className="break-all">{evidence.document.document_id}</dd>
            <dt>버전</dt><dd className="break-all">{evidence.document.version}</dd>
            <dt>SHA-256</dt><dd className="break-all">{evidence.document.sha256}</dd>
          </dl>
        </>}
        <p className="text-xs text-muted">열람은 증빙 등록·적격성 판정·공개 승인이 아닙니다. 외부 제시는 별도 승인 절차를 따릅니다.</p>
        {!resolvePdf && <p role="status" className="text-sm text-muted">파일 열람 API와 ACL 연결 전입니다. 지금은 실제 문서를 열 수 없습니다.</p>}
        {!completeRef && <p role="alert">문서 ID·버전·SHA-256 정보가 없거나 유효하지 않아 열람할 수 없습니다.</p>}
        <div className="flex flex-wrap gap-2">
          <button ref={trigger} type="button" disabled={!resolvePdf || !completeRef || open}
            className="inline-flex h-9 items-center justify-center rounded-lg bg-navy px-4 text-sm font-medium text-white hover:bg-navy/90 disabled:pointer-events-none disabled:opacity-40" onClick={() => {
            setState({ status: "loading" }); setOpen(true); setAttempt((n) => n + 1);
          }}>PDF 열기</button>
          {open && <Button type="button" variant="outline" onClick={close}>PDF 닫기</Button>}
          {canRetry && resolvePdf && <Button type="button" variant="outline" onClick={() => {
            setState({ status: "loading" }); setOpen(true); setAttempt((n) => n + 1);
          }}>다시 시도</Button>}
        </div>
        {loading && <p role="status" className="text-sm text-muted">PDF를 불러오는 중…</p>}
        {state.status === "unauthorized" && <p role="alert">PDF 열람에 인증이 필요합니다. 사용자 설정을 확인하세요.</p>}
        {state.status === "forbidden" && <p role="alert">이 문서를 열람할 권한이 없습니다. 담당자에게 접근 권한을 확인하세요.</p>}
        {state.status === "not-found" && <p role="alert">문서를 찾을 수 없습니다. 문서 버전과 등록 상태를 확인하세요.</p>}
        {state.status === "conflict" && <p role="alert">문서 버전 또는 해시가 일치하지 않습니다. 최신 문서 정보를 확인하고 다시 열어 주세요.</p>}
        {state.status === "invalid-request" && <p role="alert">문서·Action Item·사용자 요청 정보가 없거나 유효하지 않아 열람할 수 없습니다.</p>}
        {state.status === "unavailable" && <p role="alert">파일 열람 서비스가 준비되지 않았습니다.</p>}
        {state.status === "error" && <p role="alert">PDF를 표시하지 못했습니다. 다시 시도하거나 파일 제공 담당자에게 확인하세요.</p>}
        {open && frame && <>
          <form onSubmit={goToPage} className="flex flex-wrap items-center gap-2">
            <label className="text-sm" htmlFor={`${heading}-page`}>페이지</label>
            <input id={`${heading}-page`} type="text" inputMode="numeric" value={pageText}
              aria-invalid={!!pageError} aria-describedby={pageError ? `${heading}-page-error` : undefined}
              onChange={(event) => setPageText(event.target.value)} className="w-20 rounded-md border border-line p-2 text-sm" />
            <Button type="submit" variant="outline">페이지 이동</Button>
          </form>
          {pageError && <p id={`${heading}-page-error`} role="alert">{pageError}</p>}
          <iframe ref={nativeFrame} key={`${frame.url}#page=${page}`} title={`${evidence.title} PDF · ${page}페이지`}
            src={`${frame.url}#page=${page}`} referrerPolicy="no-referrer"
            className="h-[60vh] min-h-80 w-full rounded-md border border-line" />
          <p className="text-xs text-muted">브라우저 기본 PDF 뷰어를 사용합니다. 페이지 이동 지원과 표시 방식은 브라우저에 따라 다릅니다.</p>
          <Button type="button" variant="ghost" size="sm" onClick={() => { setOpen(false); setState({ status: "error" }); }}>PDF가 보이지 않아요</Button>
        </>}
      </>}
    </section>
  );
}
