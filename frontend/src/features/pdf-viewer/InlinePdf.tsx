// 그 자리에 펼치는 PDF 미리보기 (담당: 유수환). Back Room Top 5·QA 검토가 같이 씁니다. 내부 열람 API(신예림)가 확인한 파일만
import { useEffect, useRef, useState } from "react";
import type { DocRef } from "@/shared/contracts";
import type { ResolvePdf } from "./PdfEvidenceViewer";

/** 그 문서 바로 아래에 PDF (내부 열람 API가 권한·버전·해시를 확인한 파일만) */
export function InlinePdf({ document, page, resolvePdf }: { document: DocRef; page: number; resolvePdf: ResolvePdf | null }) {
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
