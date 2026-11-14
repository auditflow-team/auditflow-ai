// Front Room 결과 (담당: 유수환, contracts §5-H). 감사 완료 · Pass · Fail(+ Major/Minor) — Action Item 상태가 아니라 이력입니다.
// 2026-11-14 팀 확인: 결과 값 AUDITED(감사 완료) 추가, Fail 구분 fail_severity(MAJOR·MINOR, 없으면 검토 중). IN_FRONT_ROOM(대응 중)은 예전 값
// 서버: POST /action-items/{id}/front-room-results, GET /front-room-results?audit_session_id=
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, apiFetch } from "@/shared/api/client";
import { USE_MOCK, mockDelay } from "@/mocks";
import { getCurrentActor, jsonActorHeaders } from "@/app/actor";

export type FrontRoomResultValue = "IN_FRONT_ROOM" | "AUDITED" | "PASS" | "FAIL";
export type FailSeverity = "MAJOR" | "MINOR";

export interface FrontRoomResult {
  id: string;
  audit_session_id: string;
  action_item_id: string;
  result: FrontRoomResultValue;
  /** FAIL일 때만. null이면 검토 중 (2026-11-14) */
  fail_severity?: FailSeverity | null;
  memo: string | null;
  recorded_by: string;
  recorded_at: string;
}


/** 건별 현재 결과 = 가장 최근 기록 */
export function latestByItem(rows: readonly FrontRoomResult[]): Map<string, FrontRoomResult> {
  const out = new Map<string, FrontRoomResult>();
  for (const r of rows) {
    const cur = out.get(r.action_item_id);
    if (!cur || r.recorded_at > cur.recorded_at) out.set(r.action_item_id, r);
  }
  return out;
}

// ── 화면에서 쓰는 결과 구분 (2026-11-14): 결과 + Fail 구분을 하나로 ─────────────────────────
export type AuditOutcome = "AUDITED" | "PASS" | "FAIL_CONSIDERING" | "FAIL_MAJOR" | "FAIL_MINOR";
export const OUTCOME_LABEL: Record<AuditOutcome, string> = {
  AUDITED: "감사 완료",
  PASS: "Pass",
  FAIL_CONSIDERING: "Fail – 검토 중",
  FAIL_MAJOR: "Fail – Major",
  FAIL_MINOR: "Fail – Minor",
};
export const OUTCOME_TONE: Record<AuditOutcome, "navy" | "ok" | "bad" | "amber"> = {
  AUDITED: "navy",
  PASS: "ok",
  FAIL_CONSIDERING: "amber",
  FAIL_MAJOR: "bad",
  FAIL_MINOR: "bad",
};

/** 기록 한 줄 → 결과 구분. 예전 값 '대응 중'(IN_FRONT_ROOM)이나 기록 없음은 null */
export function outcomeOf(r: Pick<FrontRoomResult, "result" | "fail_severity"> | undefined): AuditOutcome | null {
  if (!r) return null;
  switch (r.result) {
    case "AUDITED":
      return "AUDITED";
    case "PASS":
      return "PASS";
    case "FAIL":
      return r.fail_severity === "MAJOR" ? "FAIL_MAJOR" : r.fail_severity === "MINOR" ? "FAIL_MINOR" : "FAIL_CONSIDERING";
    default:
      return null;
  }
}

/** 버튼 하나로 기록할 값 (결과 + Fail 구분) */
export function recordValueOf(outcome: AuditOutcome): { result: FrontRoomResultValue; fail_severity: FailSeverity | null } {
  switch (outcome) {
    case "AUDITED":
      return { result: "AUDITED", fail_severity: null };
    case "PASS":
      return { result: "PASS", fail_severity: null };
    case "FAIL_CONSIDERING":
      return { result: "FAIL", fail_severity: null };
    case "FAIL_MAJOR":
      return { result: "FAIL", fail_severity: "MAJOR" };
    case "FAIL_MINOR":
      return { result: "FAIL", fail_severity: "MINOR" };
  }
}

// ⚠️ MOCK — 브라우저 메모리 이력 (새로고침하면 사라짐). 권한·상태 검사는 서버에서만
const mockRows: FrontRoomResult[] = [];

export async function listResults(audit_session_id: string): Promise<FrontRoomResult[]> {
  if (USE_MOCK) return mockDelay([...mockRows].sort((a, b) => b.recorded_at.localeCompare(a.recorded_at)));
  return (await apiFetch<{ items: FrontRoomResult[] }>(`/front-room-results?audit_session_id=${audit_session_id}`, { headers: jsonActorHeaders() })).items;
}

export interface RecordInput {
  result: FrontRoomResultValue;
  fail_severity?: FailSeverity | null;
  memo?: string;
}

export async function recordResult(audit_session_id: string, action_item_id: string, input: RecordInput): Promise<FrontRoomResult> {
  const memo = (input.memo ?? "").trim() || null;
  const fail_severity = input.fail_severity ?? null;
  if (USE_MOCK) {
    const actor = getCurrentActor();
    if (actor.role !== "SCRIBE" && actor.role !== "ASSIGNEE") throw new ApiError(403, "ACCESS_DENIED", "Front Room 결과는 SCRIBE 또는 그 건의 담당자만 기록합니다", null);
    if (fail_severity && input.result !== "FAIL") throw new ApiError(422, "VALIDATION_ERROR", "fail_severity는 result가 FAIL일 때만 줄 수 있습니다", null);
    const row: FrontRoomResult = { id: crypto.randomUUID(), audit_session_id, action_item_id, result: input.result, fail_severity, memo, recorded_by: actor.actor_id, recorded_at: new Date().toISOString() };
    mockRows.push(row);
    return mockDelay(row);
  }
  return apiFetch(`/action-items/${action_item_id}/front-room-results`, {
    method: "POST",
    headers: jsonActorHeaders(),
    body: JSON.stringify({ result: input.result, fail_severity, memo }),
  });
}

const KEY = ["front-room-results"];

export function useFrontRoomResults(audit_session_id: string) {
  return useQuery({ queryKey: [...KEY, audit_session_id], queryFn: () => listResults(audit_session_id), refetchInterval: 15_000 });
}

export function useRecordResult(audit_session_id: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ action_item_id, ...input }: { action_item_id: string } & RecordInput) => recordResult(audit_session_id, action_item_id, input),
    onSuccess: () => qc.invalidateQueries({ queryKey: KEY }),
  });
}
