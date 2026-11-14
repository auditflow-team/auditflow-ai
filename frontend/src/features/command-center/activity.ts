// Command Center 최근 활동 (담당: 유수환). Audit Trail(신예림, GET /audit-events)을 읽기만 합니다.
// 문서 열람·검색 같은 세부 기록은 빼고, 업무 흐름이 보이는 주요 이벤트만 보여 줍니다 (2026-11-09 결정).
import type { AuditEvent } from "@/features/notifications/rules";

export const FEED_EVENT_TYPES = [
  "ACTION_ITEMS_EXTRACTED",
  "DEPARTMENT_ASSIGNED",
  "ASSIGNEE_CHANGED",
  "EVIDENCE_SUBMITTED",
  "ERROR_TICKET_CREATED",
  "QA_REVIEW_DECIDED",
  "RELEASE_APPROVED",
  "SCHEDULE_CONFIRMED",
  "DOCUMENT_PRESENTED",
  "FRONT_ROOM_RESULT_RECORDED",
  "AUDIT_SESSION_CLOSED",
  "EXPORT_COMPLETED",
] as const;

export const FEED_LIMIT = 20;

const str = (v: unknown): string | null => (typeof v === "string" && v ? v : null);

function sideId(e: AuditEvent, key: "before" | "after"): string | null {
  const v = e.payload[key];
  return v && typeof v === "object" ? str((v as Record<string, unknown>).assignee_id) : null;
}

export function actionItemIdOf(e: AuditEvent): string | null {
  if (e.entity_type === "action_item") return e.entity_id;
  return str(e.payload.action_item_id);
}

export function clock(iso: string, timeZone?: string): string {
  return new Date(iso).toLocaleTimeString("ko-KR", { hour: "2-digit", minute: "2-digit", hour12: false, timeZone });
}

export interface FeedLine {
  id: string;
  time: string;
  who: string;
  text: string;
  actionItemId: string | null;
}

/**
 * 기록 한 줄 → 화면 문구. labels: action_item_id → 번호(A-01), names: person_id → 이름.
 * 모르는 값은 ID 그대로 보여 줍니다.
 */
export function describe(
  e: AuditEvent,
  labels: ReadonlyMap<string, string>,
  names: ReadonlyMap<string, string>,
  timeZone?: string,
): FeedLine {
  const itemId = actionItemIdOf(e);
  const label = (itemId && labels.get(itemId)) || str(e.payload.display_no) || "Action Item";
  const name = (id: string | null) => (id ? names.get(id) ?? id : "없음");
  let text: string;
  switch (e.event_type) {
    case "ACTION_ITEMS_EXTRACTED":
      text = "감사 요청에서 Action Item 추출";
      break;
    case "DEPARTMENT_ASSIGNED":
      text = `${label} ${name(str(e.payload.assignee_id))} 담당으로 배정`;
      break;
    case "ASSIGNEE_CHANGED":
      text = `${label} 담당자 변경 ${name(sideId(e, "before"))} → ${name(sideId(e, "after"))}`;
      break;
    case "EVIDENCE_SUBMITTED":
      text = `${label} 증빙 제출`;
      break;
    case "ERROR_TICKET_CREATED":
      text = `${label} Error 생성${str(e.payload.error_code) ? ` (${e.payload.error_code})` : ""}`;
      break;
    case "QA_REVIEW_DECIDED":
      text = e.payload.decision === "APPROVED" ? `${label} 책임자 승인 → 감사 대기` : `${label} 책임자 반려`;
      break;
    case "RELEASE_APPROVED":
      text = `${label} 공개 승인`;
      break;
    case "SCHEDULE_CONFIRMED": {
      const at = str(e.payload.starts_at);
      text = `${label} 일정 확정${at ? ` ${clock(at, timeZone)}` : ""}`;
      break;
    }
    case "DOCUMENT_PRESENTED":
      text = `${label} Front Room 문서 제시`;
      break;
    case "FRONT_ROOM_RESULT_RECORDED": {
      // 2026-11-14: 감사 완료(AUDITED)와 Fail 구분(fail_severity) 추가
      const r = str(e.payload.result);
      const sev = str(e.payload.fail_severity);
      const fail = sev === "MAJOR" ? "Fail – Major" : sev === "MINOR" ? "Fail – Minor" : "Fail";
      text = `${label} Front Room 결과 ${r === "PASS" ? "Pass" : r === "FAIL" ? fail : r === "AUDITED" ? "감사 완료" : "대응 중"}`;
      break;
    }
    case "AUDIT_SESSION_CLOSED":
      text = "QA Head 감사 종료";
      break;
    case "EXPORT_COMPLETED":
      text = `ZIP Export (문서 ${Array.isArray(e.payload.included) ? e.payload.included.length : 0}건)`;
      break;
    default:
      text = e.event_type;
  }
  return { id: e.id, time: clock(e.occurred_at, timeZone), who: name(e.actor.actor_id), text, actionItemId: itemId };
}
