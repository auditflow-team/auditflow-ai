// ZIP Export 호출 (담당: 유수환, contracts §7). 서버가 요청마다 Release Gate를 다시 판정합니다 — 화면은 판단하지 않음.
// 응답이 JSON이 아니라 ZIP 파일이라 공용 apiFetch 대신 fetch를 씁니다 (오류 형식은 같은 §2 {error:{...}}).
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { API_PREFIX, ApiError, apiFetch } from "@/shared/api/client";
import type { ApiErrorBody, ListResponse } from "@/shared/contracts";
import { USE_MOCK, mockDelay } from "@/mocks";
import { actorHeaders, jsonActorHeaders } from "@/app/actor";
import type { AuditEvent } from "@/features/notifications/rules";
import { exportLineOf, fileNameFromDisposition, type ExportLine } from "./logic";

const BASE = import.meta.env.VITE_API_BASE_URL ?? "";

/** POST /audit-sessions/{id}/export → ZIP을 내려받음. 실패하면 ApiError (NOTHING_TO_EXPORT 등) */
export async function downloadExport(audit_session_id: string): Promise<string> {
  if (USE_MOCK) throw new ApiError(409, "MOCK_MODE", "MOCK 모드에서는 ZIP을 만들지 않습니다. 실제 API(?api=real)에서 내려받으세요", null);
  const res = await fetch(`${BASE}${API_PREFIX}/audit-sessions/${audit_session_id}/export`, { method: "POST", headers: actorHeaders() });
  if (!res.ok) {
    const body = (await res.json().catch(() => null)) as ApiErrorBody | null;
    throw new ApiError(res.status, body?.error.code ?? null, body?.error.message ?? res.statusText, body?.error.request_id ?? null);
  }
  const name = fileNameFromDisposition(res.headers.get("Content-Disposition"));
  const url = URL.createObjectURL(await res.blob());
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  return name;
}

/** 최근 내려받기 기록 5건 (EXPORT_COMPLETED·EXPORT_BLOCKED, Audit Trail 읽기만) */
export async function listExportHistory(audit_session_id: string): Promise<ExportLine[]> {
  if (USE_MOCK) return mockDelay([]);
  const res = await apiFetch<ListResponse<AuditEvent>>(
    `/audit-events?audit_session_id=${audit_session_id}&event_type=EXPORT_COMPLETED&event_type=EXPORT_BLOCKED&order=newest&limit=5&offset=0`,
    { headers: jsonActorHeaders() },
  );
  return res.items.map(exportLineOf);
}

export function useExportHistory(audit_session_id: string) {
  return useQuery({ queryKey: ["export-history", audit_session_id], queryFn: () => listExportHistory(audit_session_id), refetchInterval: 15_000 });
}

export function useDownloadExport(audit_session_id: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => downloadExport(audit_session_id),
    onSettled: () => qc.invalidateQueries({ queryKey: ["export-history", audit_session_id] }),
  });
}
