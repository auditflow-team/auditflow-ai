/**
 * docs/contracts.md를 TypeScript로 옮긴 공통 타입입니다.
 *
 * ⚠️ 공용 파일 — 여러 담당자가 import합니다.
 *    값·필드를 바꾸려면 contracts.md를 먼저(같은 PR에서) 갱신하고 관련 담당자와 합의하세요.
 *    (CLAUDE.md §13, ownership.md §6)
 *
 * 표기는 contracts.md와 같습니다: CONFIRMED · PROPOSED · TBD
 * 필드명은 별도 표시가 없으면 PROPOSED입니다.
 */

/** UUID 문자열 (§1, PROPOSED) */
export type Uuid = string;
/** ISO 8601 UTC 문자열 (§1, PROPOSED) */
export type IsoDateTime = string;

/** DocRef — 문서 버전 식별자. ID·버전·해시 세 값을 함께 씀 (원칙 CONFIRMED) */
export interface DocRef {
  document_id: Uuid;
  version: string;
  sha256: string;
}

/** ActorContext (§1). role 값 목록은 TBD → 문자열로 둠 */
export interface ActorContext {
  actor_id: string;
  role: string; // TBD: 값 목록 미정
  department_code: string | null;
}

/** §4.1 Action Item 상태 — PROPOSED */
export const ACTION_ITEM_STATUSES = [
  "DRAFT",
  "CONFIRMED",
  "ASSIGNED",
  "COLLECTING",
  "SUBMITTED",
  "QA_REVIEW",
  "AUDIT_READY",
] as const;
export type ActionItemStatus = (typeof ACTION_ITEM_STATUSES)[number];

/** §3.1 Action Item 공통 표현 */
export interface ActionItem {
  id: Uuid;
  audit_session_id: Uuid;
  audit_request_id: Uuid;
  /** 화면 번호 A-01 (서버가 만들 때 붙임, 읽기 전용). 감사관 없는 예전 요청은 null. 선택 필드인 것은 기존 테스트 객체 호환용 */
  display_no?: string | null;
  /** 지금 상태로 바뀐 시각 UTC (읽기 전용, 실제 API는 항상 보냄) */
  status_changed_at?: string;
  title: string;
  description: string;
  evidence_type_codes: string[]; // 코드 목록은 마스터 데이터, 형식 TBD
  status: ActionItemStatus;
  department_codes: string[];
  source: "LLM" | "MANUAL";
  /**
   * 검증·검색 범위 (2026-11-05 세 명 합의, contracts §3.1)
   * DRAFT의 null = 미확인 / CONFIRMED 이후 null = 제한 없음(범위 검사 안 함)
   */
  product_code: string | null;
  lot_code: string | null;
  change_number: string | null;
  /**
   * 담당자·책임자 person_id와 재배정 필요 여부 (contracts §3.1, 2026-11-06 합의 — 서버는 항상 보냄).
   * 배정 전(DRAFT·CONFIRMED)은 null. 선택 필드인 것은 기존 테스트 객체 호환용
   */
  assignee_id?: string | null;
  reviewer_id?: string | null;
  /** 담당자나 책임자가 비활성 → BACK_ROOM_LEAD 재배정 필요 */
  needs_reassignment?: boolean;
  /** 낙관적 잠금 (담당자 변경 요청의 expected_row_version) */
  row_version?: number;
  /** 읽기 전용 (2026-11-13 ADR-018): QA 승인됨(AUDIT_READY + 제출 증빙 모두 공개 승인) · 확정 일정 있음. 화면 단계 이름용 */
  qa_approved?: boolean;
  scheduled?: boolean;
}

/** contracts §3 인원 조회 — GET /api/v1/people (읽기 전용, 2026-11-09 합의) */
export interface Person {
  person_id: string;
  name: string;
  department_code: string;
  roles: string[];
  reviewer_id: string | null;
  active: boolean;
}

/** §3.1 감사관 명단 (세션마다, MVP는 시드 A·B) — GET /audit-sessions/{id}/auditors */
export interface Auditor {
  auditor_id: Uuid;
  audit_session_id: Uuid;
  code: string; // "A"~"Z", 세션 안에서만 고유
  name: string;
}

/** 범위 칸 이름 — 확정 요청의 unrestricted_scope_fields 값 (contracts §3.1) */
export const SCOPE_FIELDS = ["product_code", "lot_code", "change_number"] as const;
export type ScopeField = (typeof SCOPE_FIELDS)[number];

/** §4.2 Rule Engine 오류 코드 — 목록 CONFIRMED */
export type RuleErrorCode =
  | "DOC_MISSING"
  | "WRONG_VERSION"
  | "SCOPE_MISMATCH"
  | "UNAPPROVED"
  | "RESTRICTED"
  | "POTENTIAL_GAP";

/** §4.3 Error Ticket 상태 — 목록 CONFIRMED */
export type ErrorTicketStatus = "OPEN" | "ASSIGNED" | "FIX_IN_PROGRESS" | "RECHECK" | "RESOLVED" | "REJECTED";

/** §4.5 모듈 간 오류·사유 코드 — PROPOSED */
export type CommonErrorCode =
  | "ACCESS_DENIED"
  | "INVALID_STATE_TRANSITION"
  | "SEARCH_UNAVAILABLE"
  | "HASH_MISMATCH"
  | "NOT_APPROVED"
  | "APPROVAL_REVOKED"
  | "VERSION_MISMATCH"
  | "ACL_DENIED"
  | "NOTHING_TO_EXPORT";

/** §2 오류 응답 — PROPOSED */
export interface ApiErrorBody {
  error: { code: string; message: string; details: Record<string, unknown>; request_id: string };
}

/** §2 목록 응답 — PROPOSED */
export interface ListResponse<T> {
  items: T[];
  total: number;
  limit: number;
  offset: number;
}

/**
 * §5-E Back Room 틀이 패널에 주는 데이터 (PROPOSED).
 * 전달 방식(Context 등)은 세 명이 구현할 때 정함 — 현재는 React Context 초안.
 */
export interface BackRoomPanelContext {
  audit_session_id: Uuid;
  department_code: string | null;
  action_item_id: Uuid | null;
  actor: ActorContext;
}

/** §5-A 검색 요청. 범위는 보내지 않고 서버가 action_item_id로 읽음 (CONFIRMED) */
export interface SearchRequest {
  audit_session_id: Uuid;
  action_item_id: Uuid;
  query_text: string;
  evidence_type_codes?: string[]; // 받기만 하고 검색에는 아직 쓰지 않음 (매핑 TBD)
  department_codes?: string[];
  top_k?: number; // 1–5, 기본 5 (CONFIRMED)
  // ActorContext는 서버가 정함 (전달 방식 TBD, §1)
}

/** §5-A 검색 결과 1건. 적격성·승인·판정 필드를 넣지 않음 (CONFIRMED) */
export interface SearchHit {
  document: DocRef;
  title: string;
  snippet: string; // 해당 페이지 원문 추출 텍스트의 일부 (PROPOSED)
  page: number; // 1부터 세는 PDF 물리 페이지 (PROPOSED)
  relevance_score: number; // 표시용. 같은 응답 안에서만 비교
  rank: number; // 1부터
}

/** §5-A 검색 응답 (CONFIRMED) */
export interface SearchResponse {
  action_item_id: Uuid;
  hits: SearchHit[];
}

/** §5-E 검색 → 증빙 패널로 넘기는 후보. 후보는 "선택된 증빙"이 아님 (CONFIRMED) */
export interface EvidenceCandidate {
  document: DocRef;
  title: string;
  relevance_score: number; // 표시용. 적격성·승인 판단에 쓰지 않음
}
