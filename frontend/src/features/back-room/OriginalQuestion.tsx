// 원문 질문 (담당: 유수환, 2026-11-14 화면 피드백): 작업 창 머리글 아래에 그 Action Item이 나온 감사 요청 원문을 보여 줍니다.
// 우선순위: 서버 Action Item 응답의 request_text(PROPOSED, 공통 타입에는 아직 없음) → 감사 요청 목록(GET /audit-requests)의 raw_text.
// MOCK: 브라우저 안 시연 대화에서 같은 audit_request_id 메시지.
import { useQuery } from "@tanstack/react-query";
import type { ActionItem } from "@/shared/contracts";
import { USE_MOCK } from "@/mocks";
import { mockServer } from "@/mocks/server.mock";
import { listAuditRequests } from "@/features/front-room/api";

async function requestTexts(): Promise<Map<string, string>> {
  if (USE_MOCK) {
    const msgs = await mockServer.listMessages();
    return new Map(msgs.filter((m) => m.audit_request_id).map((m) => [m.audit_request_id!, m.text]));
  }
  return new Map((await listAuditRequests()).map((r) => [r.audit_request_id, r.raw_text]));
}

/** 원문 질문 텍스트 (없으면 null) */
export function useOriginalQuestion(item: ActionItem): string | null {
  const own = (item as ActionItem & { request_text?: string | null }).request_text;
  const { data } = useQuery({ queryKey: ["audit-requests", "texts"], queryFn: requestTexts, enabled: !own, staleTime: 60_000 });
  return own?.trim() || data?.get(item.audit_request_id) || null;
}

export function OriginalQuestion({ item }: { item: ActionItem }) {
  const text = useOriginalQuestion(item);
  return (
    <div className="rounded-lg bg-canvas px-3 py-2 text-sm">
      <div className="mb-0.5 text-xs font-semibold text-muted">원문 질문</div>
      <p className="whitespace-pre-wrap break-words">{text ?? "원문을 불러오지 못했습니다."}</p>
    </div>
  );
}
