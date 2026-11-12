/**
 * 공용 API 클라이언트 — contracts.md §2 공통 규칙(PROPOSED)만 반영합니다.
 * 각 담당자는 자기 API 호출 함수를 자기 feature 폴더에 두고 이 함수를 사용합니다.
 * ⚠️ 공용 파일 — 변경 시 사용하는 담당자와 합의 (ownership.md §6)
 */
import type { ApiErrorBody, ListResponse } from "@/shared/contracts";

const BASE = import.meta.env.VITE_API_BASE_URL ?? "";
export const API_PREFIX = "/api/v1";

export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string | null,
    message: string,
    readonly requestId: string | null,
    /** 오류 응답의 details (contracts §2). 예: 409 {reason: "OPEN_BLOCKING_TICKETS", error_ticket_ids: [...]} */
    readonly details: Record<string, unknown> = {},
  ) {
    super(message);
  }
}

export async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${BASE}${API_PREFIX}${path}`, {
    headers: { "Content-Type": "application/json", ...init?.headers },
    ...init,
  });
  if (!res.ok) {
    const body = (await res.json().catch(() => null)) as ApiErrorBody | null;
    throw new ApiError(
      res.status, body?.error.code ?? null, body?.error.message ?? res.statusText, body?.error.request_id ?? null, body?.error.details ?? {},
    ); // prettier-ignore
  }
  return res.json() as Promise<T>;
}

/** 목록 API: ?limit=&offset= */
export function apiList<T>(path: string, limit = 50, offset = 0) {
  const sep = path.includes("?") ? "&" : "?";
  return apiFetch<ListResponse<T>>(`${path}${sep}limit=${limit}&offset=${offset}`);
}
