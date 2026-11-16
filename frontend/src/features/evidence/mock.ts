/**
 * ⚠️ MOCK 서버 — 증빙·검증·QA 백엔드(backend/app/governance, 신예림)의 동작을 브라우저 메모리에서 흉내 냅니다.
 * 새로고침하면 초기화됩니다. 실제 API가 연결되면(USE_MOCK=false) 쓰지 않습니다.
 *  - 문서별 판정(finding)은 실제 Rule Engine·Context Checker 결과를 옮긴 mockData.ts를 씁니다 (규칙을 다시 만들지 않음)
 *  - 필수 증빙(REQ-00·01), 티켓 생성·정리, 상태 이동은 backend/app/governance/evidence.py 흐름을 따라 합니다
 *  - searchResults: 검색 패널(최윤지, features/search)이 쓰는 MOCK 검색 결과. 증빙 패널은 쓰지 않음 (후보는 context로 받음)
 *  - Audit Trail 기록은 실제 서버에서 함. 여기서는 하지 않음
 * Action Item의 초기 상태·요청 코드는 frontend/src/mocks(유수환)에서 읽기만 합니다. 이 MOCK의 상태 변경은 그쪽 목록에 반영되지 않습니다.
 */
import { ApiError } from "@/shared/api/client";
import type { ActionItemStatus, DocRef, ErrorTicketStatus } from "@/shared/contracts";
import { MOCK_ACTION_ITEMS, mockDelay } from "@/mocks";
import { MOCK_CANDIDATES_BY_ITEM, MOCK_RULE_VERSIONS } from "./mockData";
import type {
  EvidenceStatus, MockSearchResult, Finding, QaPage, ReleaseApproval, ReleaseStatus, Selection, SubmissionResult, Ticket, TicketPage,
} from "./types"; // prettier-ignore

type MockDoc = (typeof MOCK_CANDIDATES_BY_ITEM)[keyof typeof MOCK_CANDIDATES_BY_ITEM][number];

interface ItemState {
  status: ActionItemStatus;
  row_version: number;
  title: string;
  codes: string[];
  selections: Selection[];
  lastValidation: EvidenceStatus["latest_validation"];
}

const TICKET_TRANSITIONS: Record<ErrorTicketStatus, ErrorTicketStatus[]> = {
  OPEN: ["ASSIGNED", "REJECTED"],
  ASSIGNED: ["FIX_IN_PROGRESS", "REJECTED"],
  FIX_IN_PROGRESS: ["RECHECK", "REJECTED"],
  RECHECK: ["RESOLVED", "FIX_IN_PROGRESS", "REJECTED"],
  RESOLVED: [],
  REJECTED: [],
};
const OPEN: ErrorTicketStatus[] = ["OPEN", "ASSIGNED", "FIX_IN_PROGRESS", "RECHECK"];

const uuid = () => crypto.randomUUID();
const now = () => new Date().toISOString();
const notFound = (m = "리소스 없음") => new ApiError(404, "NOT_FOUND", m, null);
const invalid = (m: string) => new ApiError(409, "INVALID_STATE_TRANSITION", m, null);
const stale = () => new ApiError(409, "ROW_VERSION_CONFLICT", "다른 사용자가 먼저 바꿨습니다. 새로 불러온 뒤 다시 시도하세요", null);
const sameRef = (a: DocRef, b: DocRef) => a.document_id === b.document_id && a.version === b.version && a.sha256 === b.sha256;

const items = new Map<string, ItemState>(
  MOCK_ACTION_ITEMS.map((i) => [i.id, { status: i.status, row_version: 1, title: i.title, codes: [...i.evidence_type_codes], selections: [], lastValidation: null }]),
);
let tickets: Ticket[] = [];
/** 업로드한 문서 (2026-11-13): 규칙의 문서별 판정·필수 증빙 누락을 받지 않고 사람이 봄 (서버와 같음) */
const uploaded = new Set<string>();
const approvals: (ReleaseApproval & { audit_session_id: string })[] = [];
// 건별 QA 승인 기록 (서버 action_items.qa_approved_at과 같은 뜻, 2026-11-16). 문서 공개 승인과 따로 — QA가 그 건을 직접 승인해야 들어감
const qaApprovedItems = new Set<string>();
const isQaApproved = (id: string, it: ItemState, submitted: DocRef[]) =>
  it.status === "AUDIT_READY" && qaApprovedItems.has(id) && submitted.length > 0 &&
  submitted.every((ref) => approvals.some((a) => a.status === "ACTIVE" && sameRef(a.document, ref)));

function item(id: string): ItemState {
  const it = items.get(id);
  if (!it) throw notFound(`Action Item ${id}이(가) 없습니다`);
  return it;
}

function mockDoc(itemId: string, documentId: string): MockDoc | undefined {
  const all = Object.values(MOCK_CANDIDATES_BY_ITEM).flat() as MockDoc[];
  return (MOCK_CANDIDATES_BY_ITEM[itemId as keyof typeof MOCK_CANDIDATES_BY_ITEM] as readonly MockDoc[] | undefined)
    ?.find((d) => d.document.document_id === documentId) ?? all.find((d) => d.document.document_id === documentId);
}

function requireCollecting(it: ItemState) {
  if (it.status === "ASSIGNED") {
    it.status = "COLLECTING";
    it.row_version += 1;
  } else if (it.status !== "COLLECTING") {
    throw invalid(`Action Item이 ${it.status} 상태라 증빙을 바꿀 수 없습니다 (COLLECTING에서만 가능)`);
  }
}

function view(id: string): EvidenceStatus {
  const it = item(id);
  return {
    action_item_id: id,
    status: it.status,
    row_version: it.row_version,
    selections: it.selections.map((s) => ({ ...s })),
    open_tickets: tickets.filter((t) => t.action_item_id === id && OPEN.includes(t.status)),
    latest_validation: it.lastValidation,
  };
}

/** MOCK 문서 제목 (서버 응답의 selection.title 흉내) */
const titleOf = (documentId: string) =>
  Object.values(MOCK_CANDIDATES_BY_ITEM).flat().find((d) => d.document.document_id === documentId)?.title ?? null;

/** 책임자·QA가 만든 OTHER 티켓이 고쳐져 그 단계의 결정을 기다리는지 — 앞 단계 진입을 막지 않음 (contracts §4.3, QA는 2026-11-13) */
const awaitingReviewer = (t: Ticket) => t.error_code === "OTHER" && (t.created_stage === "REVIEWER" || t.created_stage === "QA") && t.status === "RECHECK";
const awaitingQa = (t: Ticket) => t.error_code === "OTHER" && t.created_stage === "QA" && t.status === "RECHECK";
/** 서버처럼 만들 때 부서 자동 배정 → '수정 중'으로 시작 (2026-11-13) */
const otherTicket = (itemId: string, stage: "ASSIGNEE" | "REVIEWER" | "QA", reason: string, actorId: string, documentId: string | null): Ticket => ({
  id: uuid(), action_item_id: itemId, document_id: documentId, error_code: "OTHER", severity: "BLOCKING", rule_id: "HUMAN",
  rule_set_version: "HUMAN", message: reason, status: "FIX_IN_PROGRESS", assigned_department: "QA", row_version: 1, created_at: now(),
  created_stage: stage, created_by: actorId, ticket_reason: reason,
}); // prettier-ignore
const keyOf = (f: { error_code: string; rule_id: string; document_id: string | null }) => `${f.error_code}|${f.rule_id}|${f.document_id ?? ""}`;

export const evidenceMock = {
  /** 검색 패널 자리를 흉내 냄. relevance_score는 표시용 가짜 값 (판정에 쓰지 않음) */
  searchResults: (itemId: string): Promise<MockSearchResult[]> =>
    mockDelay(
      ((MOCK_CANDIDATES_BY_ITEM[itemId as keyof typeof MOCK_CANDIDATES_BY_ITEM] ?? []) as readonly MockDoc[]).map((d, i) => ({
        document: { ...d.document }, title: d.title, doc_key: d.doc_key, relevance_score: Math.round((0.95 - i * 0.07) * 100) / 100,
      })), // prettier-ignore
    ),

  status: (itemId: string) => mockDelay(view(itemId)),

  select(itemId: string, document: DocRef) {
    const it = item(itemId);
    requireCollecting(it);
    const existing = it.selections.find((s) => s.document.document_id === document.document_id);
    if (existing && existing.status !== "EXCLUDED") throw invalid("이미 선택된 증빙입니다");
    if (existing) Object.assign(existing, { status: "SELECTED", exclusion_reason: null, document });
    else it.selections.push({ document, status: "SELECTED", attached_manually: false, exclusion_reason: null, selected_by: "demo-user", title: titleOf(document.document_id) });
    return mockDelay(view(itemId));
  },

  exclude(itemId: string, documentId: string, reason: string) {
    if (!reason.trim()) throw new ApiError(422, "VALIDATION_ERROR", "증빙을 제외하려면 사유가 필요합니다", null);
    const it = item(itemId);
    requireCollecting(it);
    const s = it.selections.find((x) => x.document.document_id === documentId && x.status !== "EXCLUDED");
    if (!s) throw notFound("선택된 증빙이 아닙니다");
    Object.assign(s, { status: "EXCLUDED", exclusion_reason: reason });
    return mockDelay(view(itemId));
  },

  submit(itemId: string, expected_row_version?: number): Promise<SubmissionResult> {
    const it = item(itemId);
    if (expected_row_version !== undefined && expected_row_version !== it.row_version) throw stale();
    if (it.status !== "COLLECTING") throw invalid(`Action Item을 ${it.status}에서 SUBMITTED(으)로 바꿀 수 없습니다`);
    const active = it.selections.filter((s) => s.status !== "EXCLUDED");
    active.forEach((s) => (s.status = "SUBMITTED"));

    const findings: Finding[] = [];
    const present = new Set<string>();
    const hasUpload = active.some((s) => uploaded.has(s.document.document_id));
    for (const s of active) {
      const d = mockDoc(itemId, s.document.document_id);
      if (!d) continue;
      const code: string = d.evidence_type_code; // 데이터에 따라 OTHER일 수 있음 (as const 타입 좁힘 해제)
      if (code && code !== "OTHER") present.add(code);
      d.findings.forEach((f) => findings.push({ ...(f as Omit<Finding, "document">), document: s.document } as Finding));
    }
    // 필수 증빙 (Matrix v1: 요청 코드 자신만 필수, 요청 코드가 없으면 판단 불가)
    if (!active.length) findings.push({ error_code: "DOC_MISSING", severity: "BLOCKING", rule_id: "REQ-00", document: null, message: "제출된 증빙이 없습니다" });
    else if (!it.codes.length || it.codes.includes("OTHER"))
      findings.push({ error_code: "POTENTIAL_GAP", severity: "WARNING", rule_id: "REQ-02", document: null, message: "필수 증빙을 판단할 수 없습니다. 사람이 확인해야 합니다" });
    else if (!hasUpload)
      for (const c of [...new Set(it.codes)].sort())
        if (!present.has(c)) findings.push({ error_code: "DOC_MISSING", severity: "BLOCKING", rule_id: "REQ-01", document: null, message: `필수 증빙 '${c}'이(가) 제출되지 않았습니다` });

    // 티켓 정리: 같은 오류의 열린 티켓은 새로 만들지 않음, RECHECK 티켓은 해결/재수정
    const open = tickets.filter((t) => t.action_item_id === itemId && OPEN.includes(t.status));
    const openKeys = new Map(open.map((t) => [keyOf(t), t]));
    const foundKeys = new Set<string>();
    const created: string[] = [], resolved: string[] = [], reopened: string[] = []; // prettier-ignore
    for (const f of findings) {
      const k = keyOf({ error_code: f.error_code, rule_id: f.rule_id, document_id: f.document?.document_id ?? null });
      if (foundKeys.has(k)) continue;
      foundKeys.add(k);
      if (!openKeys.has(k)) {
        const t: Ticket = {
          id: uuid(), action_item_id: itemId, document_id: f.document?.document_id ?? null, error_code: f.error_code, severity: f.severity,
          rule_id: f.rule_id, rule_set_version: MOCK_RULE_VERSIONS.rule_set_version, message: f.message, status: "OPEN",
          assigned_department: null, row_version: 1, created_at: now(), created_stage: null, created_by: null, ticket_reason: null,
        }; // prettier-ignore
        tickets.push(t);
        created.push(t.id);
      }
    }
    for (const [k, t] of openKeys) {
      if (t.status !== "RECHECK") continue;
      if (t.error_code === "OTHER") {
        // 사람이 만든 티켓은 재검증으로 닫지 않음. 담당자 단계 것만 이 제출로 닫고, 책임자 단계 것은 책임자가 결정 (서버와 같음)
        if (t.created_stage === "ASSIGNEE") {
          t.status = "RESOLVED";
          t.row_version += 1;
          resolved.push(t.id);
        }
        continue;
      }
      t.status = foundKeys.has(k) ? "FIX_IN_PROGRESS" : "RESOLVED";
      t.row_version += 1;
      (foundKeys.has(k) ? reopened : resolved).push(t.id);
    }
    const blocking = tickets.some((t) => t.action_item_id === itemId && t.severity === "BLOCKING" && OPEN.includes(t.status) && !awaitingReviewer(t));
    it.status = blocking ? "COLLECTING" : "QA_REVIEW";
    it.row_version += 2;
    const passed = !findings.some((f) => f.severity === "BLOCKING");
    const validated_at = now();
    it.lastValidation = {
      passed, rule_set_version: MOCK_RULE_VERSIONS.rule_set_version, validated_at, context_check_status: "RUN",
      error_codes: [...new Set(findings.map((f) => f.error_code))].sort(),
    }; // prettier-ignore
    return mockDelay({
      validation: { action_item_id: itemId, passed, findings, rule_set_version: MOCK_RULE_VERSIONS.rule_set_version, validated_at },
      created_tickets: created, resolved_tickets: resolved, reopened_tickets: reopened, action_item_status: it.status,
    }); // prettier-ignore
  },

  listTickets(_sessionId: string, openOnly: boolean): Promise<TicketPage> {
    const rows = tickets
      .filter((t) => !openOnly || OPEN.includes(t.status))
      .sort((a, b) => Number(a.severity !== "BLOCKING") - Number(b.severity !== "BLOCKING") || a.created_at.localeCompare(b.created_at));
    return mockDelay({ items: rows.map((t) => ({ ...t })), total: rows.length, limit: 50, offset: 0 });
  },

  changeTicket(id: string, to: ErrorTicketStatus, expected_row_version: number, reason?: string, department?: string) {
    const t = tickets.find((x) => x.id === id);
    if (!t) throw notFound();
    if (t.row_version !== expected_row_version) throw stale();
    if (!TICKET_TRANSITIONS[t.status].includes(to)) throw invalid(`Error Ticket을 ${t.status}에서 ${to}(으)로 바꿀 수 없습니다`);
    if (to === "REJECTED" && !reason) throw invalid("티켓을 REJECTED로 종결하려면 사유가 필요합니다");
    if (to === "ASSIGNED") {
      const dept = department || t.assigned_department;
      if (!dept) throw invalid("ASSIGNED로 바꾸려면 담당 부서가 필요합니다");
      t.assigned_department = dept;
    }
    t.status = to;
    t.row_version += 1;
    tickets = [...tickets];
    return mockDelay({ ...t });
  },

  qaQueue(sessionId: string, includeReady = false): Promise<QaPage> {
    const rows = [...items.entries()]
      .filter(([, it]) => it.status === "QA_REVIEW" || (includeReady && it.status === "AUDIT_READY"))
      .map(([id, it]) => {
        const submitted = it.selections.filter((s) => s.status === "SUBMITTED").map((s) => s.document);
        const release_status: Record<string, ReleaseStatus> = {};
        const active_approval_ids: Record<string, string> = {};
        for (const ref of submitted) {
          const mine = approvals.filter((a) => a.audit_session_id === sessionId && sameRef(a.document, ref));
          const active = mine.find((a) => a.status === "ACTIVE");
          release_status[ref.document_id] = active ? "ACTIVE" : mine.length ? "REVOKED" : "NONE";
          if (active) active_approval_ids[ref.document_id] = active.id;
        }
        return {
          action_item_id: id, title: it.title, row_version: it.row_version, submitted, release_status, active_approval_ids,
          latest_validation: it.lastValidation, qa_approved: isQaApproved(id, it, submitted),
          warnings: tickets.filter((t) => t.action_item_id === id && t.severity === "WARNING" && OPEN.includes(t.status)),
        }; // prettier-ignore
      });
    return mockDelay({ items: rows, total: rows.length, limit: 50, offset: 0 });
  },

  qaDecision(itemId: string, decision: "APPROVE" | "REJECT", actorId: string, reason?: string) {
    const it = item(itemId);
    if (it.status !== "QA_REVIEW") throw invalid(`Action Item을 ${it.status}에서 바꿀 수 없습니다`);
    if (decision === "REJECT" && !reason?.trim()) throw invalid("QA 반려에는 사유가 필요합니다");
    // 책임자 단계 OTHER 중 RECHECK: 승인 → RESOLVED, 반려 → FIX_IN_PROGRESS (서버 decide_review와 같음)
    for (const t of tickets.filter((x) => x.action_item_id === itemId && awaitingReviewer(x))) {
      t.status = decision === "APPROVE" ? "RESOLVED" : "FIX_IN_PROGRESS";
      t.row_version += 1;
    }
    if (decision === "APPROVE" && tickets.some((t) => t.action_item_id === itemId && t.severity === "BLOCKING" && OPEN.includes(t.status)))
      throw invalid("해결되지 않은 BLOCKING 오류가 있어 AUDIT_READY로 갈 수 없습니다");
    it.status = decision === "APPROVE" ? "AUDIT_READY" : "COLLECTING";
    it.row_version += 1;
    if (decision === "REJECT") tickets.push(otherTicket(itemId, "REVIEWER", reason!, actorId, null)); // 반려 사유 = OTHER 티켓
    tickets = [...tickets];
    return mockDelay({ action_item_id: itemId, status: it.status, row_version: it.row_version });
  },

  /** 담당자 PDF 업로드 (MOCK: 파일은 저장하지 않고 이름만 증빙으로 붙임) */
  upload(itemId: string, fileName: string) {
    const it = item(itemId);
    requireCollecting(it);
    if (!fileName.toLowerCase().endsWith(".pdf")) throw invalid("PDF 파일만 올릴 수 있습니다");
    const document: DocRef = { document_id: uuid(), version: "v1.0", sha256: uuid().replace(/-/g, "").padEnd(64, "0") };
    uploaded.add(document.document_id);
    it.selections.push({ document, status: "SELECTED", attached_manually: true, exclusion_reason: null, selected_by: "demo-user", title: fileName.replace(/\.pdf$/i, ""), uploaded: true });
    return mockDelay(view(itemId));
  },

  /** QA 검토 (서버 qa_check.decide_qa와 같은 흐름) */
  qaCheck(itemId: string, decision: "APPROVE" | "REJECT", actorId: string, reason?: string) {
    const it = item(itemId);
    if (it.status !== "AUDIT_READY") throw invalid(`QA 검토는 책임자 승인 뒤(AUDIT_READY)에만 할 수 있습니다 (현재 ${it.status})`);
    if (decision === "REJECT" && !reason?.trim()) throw invalid("QA Fail에는 사유가 필요합니다");
    const submitted = it.selections.filter((s) => s.status === "SUBMITTED").map((s) => s.document);
    for (const t of tickets.filter((x) => x.action_item_id === itemId && awaitingQa(x))) {
      t.status = decision === "APPROVE" ? "RESOLVED" : "FIX_IN_PROGRESS";
      t.row_version += 1;
    }
    const session = MOCK_ACTION_ITEMS.find((i) => i.id === itemId)?.audit_session_id ?? "";
    for (const ref of submitted) {
      const active = approvals.find((a) => a.status === "ACTIVE" && sameRef(a.document, ref));
      if (decision === "APPROVE" && !active)
        approvals.push({ id: uuid(), audit_session_id: session, document: ref, status: "ACTIVE", approved_by: actorId, approved_at: now() });
      if (decision === "REJECT" && active) (active as { status: string }).status = "REVOKED";
    }
    if (decision === "APPROVE") qaApprovedItems.add(itemId);
    if (decision === "REJECT") {
      it.status = "COLLECTING";
      it.row_version += 1;
      qaApprovedItems.delete(itemId); // 감사 대기를 떠나면 기록을 비움 (서버 상태 머신과 같음)
      tickets.push(otherTicket(itemId, "QA", reason!, actorId, null));
    }
    tickets = [...tickets];
    const qa_approved = isQaApproved(itemId, it, submitted);
    return mockDelay({ action_item_id: itemId, status: it.status, row_version: it.row_version, qa_approved });
  },

  /** 담당자 문제 보고 — 서버 규칙: 그 건의 담당자만(MOCK은 담당자 정보가 없어 확인 생략), ASSIGNED·COLLECTING만, 사유 필수 */
  reportProblem(itemId: string, reason: string, actorId: string, documentId: string | null) {
    const it = item(itemId);
    if (it.status !== "ASSIGNED" && it.status !== "COLLECTING")
      throw invalid(`Action Item이 ${it.status} 상태라 문제를 보고할 수 없습니다 (ASSIGNED·COLLECTING만)`);
    if (!reason.trim()) throw new ApiError(422, "VALIDATION_ERROR", "사유가 비어 있습니다", null);
    const t = otherTicket(itemId, "ASSIGNEE", reason, actorId, documentId);
    tickets = [...tickets, t];
    return mockDelay({ ...t });
  },

  approveRelease(sessionId: string, document: DocRef) {
    if (approvals.some((a) => a.audit_session_id === sessionId && a.status === "ACTIVE" && sameRef(a.document, document)))
      throw invalid("이미 공개 승인된 문서 버전입니다");
    // 조건 A (contracts §3.2, 2026-11-11): 그 문서에 열린 BLOCKING 티켓이 있으면 409 + 티켓 목록
    const blocking = tickets.filter((t) => t.document_id === document.document_id && t.severity === "BLOCKING" && OPEN.includes(t.status));
    if (blocking.length)
      throw new ApiError(409, "INVALID_STATE_TRANSITION", "이 문서에 열린 BLOCKING 오류 티켓이 있어 공개 승인할 수 없습니다", null, {
        reason: "OPEN_BLOCKING_TICKETS",
        error_ticket_ids: blocking.map((t) => t.id),
      });
    const a = { id: uuid(), audit_session_id: sessionId, document, status: "ACTIVE" as const, approved_by: "demo-user", approved_at: now() };
    approvals.push(a);
    return mockDelay(a);
  },

  revokeRelease(approvalId: string, reason: string) {
    if (!reason.trim()) throw new ApiError(422, "VALIDATION_ERROR", "무효화 사유가 필요합니다", null);
    const a = approvals.find((x) => x.id === approvalId);
    if (!a) throw notFound("공개 승인이 없습니다");
    if (a.status !== "ACTIVE") throw invalid("이미 무효화된 승인입니다");
    (a as { status: string }).status = "REVOKED";
    return mockDelay({ ...a });
  },
};
