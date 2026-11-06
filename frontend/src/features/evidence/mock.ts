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
const stale = () => new ApiError(409, "INVALID_STATE_TRANSITION", "다른 사용자가 먼저 바꿨습니다 (STALE_VERSION)", null);
const sameRef = (a: DocRef, b: DocRef) => a.document_id === b.document_id && a.version === b.version && a.sha256 === b.sha256;

const items = new Map<string, ItemState>(
  MOCK_ACTION_ITEMS.map((i) => [i.id, { status: i.status, row_version: 1, title: i.title, codes: [...i.evidence_type_codes], selections: [], lastValidation: null }]),
);
let tickets: Ticket[] = [];
const approvals: (ReleaseApproval & { audit_session_id: string })[] = [];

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
    else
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
          assigned_department: null, row_version: 1, created_at: now(),
        }; // prettier-ignore
        tickets.push(t);
        created.push(t.id);
      }
    }
    for (const [k, t] of openKeys) {
      if (t.status !== "RECHECK") continue;
      t.status = foundKeys.has(k) ? "FIX_IN_PROGRESS" : "RESOLVED";
      t.row_version += 1;
      (foundKeys.has(k) ? reopened : resolved).push(t.id);
    }
    const blocking = tickets.some((t) => t.action_item_id === itemId && t.severity === "BLOCKING" && OPEN.includes(t.status));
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

  qaQueue(sessionId: string): Promise<QaPage> {
    const rows = [...items.entries()]
      .filter(([, it]) => it.status === "QA_REVIEW")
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
          latest_validation: it.lastValidation,
          warnings: tickets.filter((t) => t.action_item_id === id && t.severity === "WARNING" && OPEN.includes(t.status)),
        }; // prettier-ignore
      });
    return mockDelay({ items: rows, total: rows.length, limit: 50, offset: 0 });
  },

  qaDecision(itemId: string, decision: "APPROVE" | "REJECT", reason?: string) {
    const it = item(itemId);
    if (it.status !== "QA_REVIEW") throw invalid(`Action Item을 ${it.status}에서 바꿀 수 없습니다`);
    if (decision === "REJECT" && !reason) throw invalid("QA 반려에는 사유가 필요합니다");
    it.status = decision === "APPROVE" ? "AUDIT_READY" : "COLLECTING";
    it.row_version += 1;
    return mockDelay({ action_item_id: itemId, status: it.status, row_version: it.row_version });
  },

  approveRelease(sessionId: string, document: DocRef) {
    if (approvals.some((a) => a.audit_session_id === sessionId && a.status === "ACTIVE" && sameRef(a.document, document)))
      throw invalid("이미 공개 승인된 문서 버전입니다");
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
