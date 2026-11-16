// 증빙·검증·QA API 응답 타입 (제공: 신예림, backend/app/api/governance.py). 경로·필드는 contracts §3 PROPOSED.
import type { ActionItemStatus, DocRef, ErrorTicketStatus, EvidenceCandidate, IsoDateTime, ListResponse, RuleErrorCode, Uuid } from "@/shared/contracts";

export type Severity = "BLOCKING" | "WARNING";

/** contracts §5-B finding */
export interface Finding {
  error_code: RuleErrorCode;
  severity: Severity;
  rule_id: string;
  document: DocRef | null;
  message: string;
}

/** contracts §5-B 검증 결과 */
export interface ValidationResult {
  action_item_id: Uuid;
  passed: boolean;
  findings: Finding[];
  rule_set_version: string;
  validated_at: IsoDateTime;
}

export interface SubmissionResult {
  validation: ValidationResult;
  created_tickets: Uuid[];
  resolved_tickets: Uuid[];
  reopened_tickets: Uuid[];
  action_item_status: ActionItemStatus;
}

export type SelectionStatus = "SELECTED" | "EXCLUDED" | "SUBMITTED";

export interface Selection {
  document: DocRef;
  status: SelectionStatus;
  attached_manually: boolean;
  exclusion_reason: string | null;
  selected_by: string;
  title: string | null; // 문서 제목 (표시용)
  /** 담당자가 올린 문서 (2026-11-14). 화면 제목 앞에 [업로드 문서]를 붙임 */
  uploaded?: boolean;
}

/** 사람이 만드는 티켓 코드 (contracts §4.2·§4.3 OTHER, PROPOSED). Rule Engine은 내지 않음 */
export type TicketErrorCode = RuleErrorCode | "OTHER";
/** OTHER 티켓을 만든 단계 (contracts §4.3) */
export type TicketCreatedStage = "ASSIGNEE" | "REVIEWER" | "QA";

export interface Ticket {
  id: Uuid;
  action_item_id: Uuid;
  document_id: Uuid | null;
  error_code: TicketErrorCode;
  severity: Severity;
  rule_id: string;
  rule_set_version: string;
  message: string;
  status: ErrorTicketStatus;
  assigned_department: string | null;
  row_version: number; // 상태 변경 때 expected_row_version으로 다시 보냄
  created_at: IsoDateTime;
  // OTHER(사람이 만든 티켓)만 값이 있음, 나머지는 null (contracts §4.3)
  created_stage: TicketCreatedStage | null;
  created_by: string | null;
  ticket_reason: string | null;
}

export interface ValidationSummary {
  passed: boolean;
  rule_set_version: string;
  error_codes: RuleErrorCode[];
  context_check_status: "RUN" | "NOT_CONNECTED" | null;
  validated_at: IsoDateTime;
}

/** GET /action-items/{id}/evidence */
export interface EvidenceStatus {
  action_item_id: Uuid;
  status: ActionItemStatus;
  row_version: number;
  selections: Selection[];
  open_tickets: Ticket[];
  latest_validation: ValidationSummary | null;
}

export type ReleaseStatus = "ACTIVE" | "REVOKED" | "NONE";

/** GET /audit-sessions/{id}/qa-review 항목. 공개 승인 상태는 문서(DocRef)별 — AUDIT_READY와 별개 (contracts §4.4) */
export interface QaReviewItem {
  action_item_id: Uuid;
  title: string;
  row_version: number;
  submitted: DocRef[];
  warnings: Ticket[];
  release_status: Record<Uuid, ReleaseStatus>;
  active_approval_ids: Record<Uuid, Uuid>; // document_id → 유효한 공개 승인 ID (무효화에 씀)
  latest_validation: ValidationSummary | null;
  /** 이 건의 QA 승인 여부 (2026-11-16, 서버 건별 기록). 문서 공개 승인과 다름 — 같은 문서를 다른 건이 QA 승인해도 false일 수 있음 */
  qa_approved?: boolean;
}

/** contracts §3.2 공개 승인 */
export interface ReleaseApproval {
  id: Uuid;
  document: DocRef;
  status: "ACTIVE" | "REVOKED";
  approved_by: string;
  approved_at: IsoDateTime;
}

export type TicketPage = ListResponse<Ticket>;
export type QaPage = ListResponse<QaReviewItem>;

/** [MOCK] 검색 패널(최윤지)이 실제 검색 API 연결 전까지 쓰는 검색 결과. 계약의 EvidenceCandidate + 표시용 doc_key */
export interface MockSearchResult extends EvidenceCandidate {
  doc_key: string;
}
