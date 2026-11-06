import { useEffect, useMemo, useState } from "react";
import { ApiError } from "@/shared/api/client";
import type { DocRef } from "@/shared/contracts";
import { Badge } from "@/shared/ui/badge";
import { docRefKey, verifyPrecheckResponse, type PrecheckDocuments, type PrecheckResponse } from "./precheckApi";

type CheckState = { key: string } & (
  | { status: "idle" }
  | { status: "disconnected" }
  | { status: "loading" }
  | { status: "error"; message: string }
  | { status: "done"; response: PrecheckResponse }
);

export function useSearchPrecheck(actionItemId: string | null, documents: DocRef[], revision: number, precheck?: PrecheckDocuments) {
  const serialized = JSON.stringify(documents);
  // Candidate/PDF UI changes must not trigger another batch request.
  const refs = useMemo<DocRef[]>(() => JSON.parse(serialized), [serialized]);
  const key = JSON.stringify([actionItemId, revision, serialized]);
  const [state, setState] = useState<CheckState>({ key: "", status: "idle" });
  useEffect(() => {
    if (!actionItemId || !refs.length) { setState({ key, status: "idle" }); return; }
    if (!precheck) { setState({ key, status: "disconnected" }); return; }
    const controller = new AbortController();
    setState({ key, status: "loading" });
    void (async () => {
      try {
        const response = await precheck(refs, controller.signal);
        if (!controller.signal.aborted) setState({ key, status: "done", response: verifyPrecheckResponse(response, actionItemId, refs) });
      } catch (error) {
        if (controller.signal.aborted) return;
        const status = error instanceof ApiError ? error.status : undefined;
        const message = status === 403 ? "요청한 문서의 검사 권한을 확인하세요."
          : status === 404 ? "Action Item을 찾을 수 없습니다."
          : status === 409 ? "현재 Action Item 상태에서는 검사할 수 없습니다."
          : status === 422 ? "검사 요청 정보를 확인하세요."
          : status === 503 ? "검사 서비스를 이용할 수 없습니다."
          : "검사 결과를 가져오지 못했습니다. 다시 검색해 주세요.";
        setState({ key, status: "error", message });
      }
    })();
    return () => controller.abort();
  }, [actionItemId, key, refs, precheck]);
  // Suppress previous badges synchronously, before effect cleanup/setup runs.
  return state.key === key ? state : { key, status: !refs.length ? "idle" : precheck ? "loading" : "disconnected" } as CheckState;
}

export function PrecheckSummary({ check }: { check: CheckState }) {
  if (check.status === "idle") return null;
  if (check.status === "loading") return <p role="status" className="text-xs text-muted">Top 5 미리 검사 중…</p>;
  if (check.status === "disconnected") return <p role="status" className="text-xs text-muted">미리 검사 API 미연결</p>;
  if (check.status === "error") return <p role="alert" className="text-xs text-bad">미리 검사 불가 · {check.message}</p>;
  return <div className="space-y-1 text-xs text-muted">
    <p>미리 검사 규칙 버전: {check.response.rule_set_version}</p>
    {check.response.context_check_status === "NOT_CONNECTED" && <p role="status">본문 검사 미연결 · CLEAR도 본문 확인 없이 나온 결과입니다.</p>}
  </div>;
}

export function PrecheckBadge({ check, document }: { check: CheckState; document: DocRef }) {
  if (check.status === "idle") return null;
  if (check.status === "loading") return <Badge>미리 검사 중…</Badge>;
  if (check.status === "disconnected") return <Badge>미리 검사 미연결</Badge>;
  if (check.status === "error") return <Badge>미리 검사 불가</Badge>;
  const result = check.response.results.find((item) => docRefKey(item.document) === docRefKey(document));
  if (!result) return <Badge>미리 검사 불가</Badge>;
  const label = { BLOCKING: "막는 오류", WARNING: "확인 필요", CLEAR: "걸린 항목 없음" }[result.verdict];
  return <div className="space-y-1">
    <Badge tone={result.verdict === "BLOCKING" ? "bad" : result.verdict === "WARNING" ? "amber" : "neutral"}>
      {result.verdict} · 미리 검사: {label}
    </Badge>
    {result.findings.length > 0 && <details className="text-xs text-muted">
      <summary>검사 상세 {result.findings.length}건</summary>
      {result.findings.map((finding, index) => <p key={`${finding.rule_id}:${index}`} className="break-words">
        {finding.severity} · {finding.error_code} · {finding.rule_id}: {finding.message}
      </p>)}
    </details>}
  </div>;
}
