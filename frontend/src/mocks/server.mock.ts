/**
 * ⚠️ MOCK 서버 — 브라우저 메모리에서 백엔드 동작을 흉내 냅니다. 새로고침하면 초기화됩니다.
 *  - Action Item 추출: 실제는 GPT-4o-mini Structured Outputs → 여기서는 키워드 매칭
 *  - 부서 매핑: 실제는 백엔드 Python 규칙 → 여기서는 masterData.mock.ts 표
 *  - 상태 전이: 실제는 backend/app/governance/state_machine.py (신예림) → 여기서는 DRAFT→CONFIRMED→ASSIGNED만 흉내
 *    (확정 시 범위 칸 검사는 _check_scope_on_confirm과 같은 규칙)
 *  - Audit Trail 기록: 실제 서버에서 함. 여기서는 하지 않음
 */
import { ApiError } from "@/shared/api/client";
import { SCOPE_FIELDS, type ActionItem, type ScopeField } from "@/shared/contracts";
import { MOCK_ACTION_ITEMS, MOCK_AUDITORS, MOCK_MESSAGES, MOCK_REQUEST_ID, MOCK_SESSION, USE_MOCK, mockDelay, type MockMessage } from "./index";
import { MOCK_EVIDENCE_TYPES, MOCK_FALLBACK_DEPARTMENT, departmentLabel, departmentsOf, evidenceLabel } from "./masterData.mock";
import { getCurrentActor } from "@/app/actor";
import { MOCK_ASSIGNMENT_PEOPLE } from "@/features/action-items/mock";
import { recordMockAssigneeChanged } from "@/features/notifications/mock";

const db = {
  // 대화 메시지는 저장 API가 아직 없어(담당·경로 미정) 실제 API 모드에서도 이 브라우저 메모리를 씁니다.
  // 실제 API 모드에서는 미리 넣어 둔 MOCK 요청 ID를 떼어 냅니다 (DB에 없는 요청이라 화면에 빈 묶음이 생김).
  messages: USE_MOCK ? [...MOCK_MESSAGES] : MOCK_MESSAGES.map((m) => {
    const copy = { ...m };
    delete copy.audit_request_id;
    return copy;
  }),
  actionItems: [...MOCK_ACTION_ITEMS],
  // 감사 요청 → 요청한 감사관, 감사관 → 마지막 순번 (서버 next_display_no 흉내). 초기 MOCK 요청은 감사관 A의 A-01~A-03
  requestAuditor: { [MOCK_REQUEST_ID]: MOCK_AUDITORS[0].auditor_id } as Record<string, string>,
  lastSeq: { [MOCK_AUDITORS[0].auditor_id]: 3 } as Record<string, number>,
};

/** 서버와 같은 형식 A-01 (100번째부터 3자리). 쓴 번호는 다시 쓰지 않음 */
function nextDisplayNo(auditor_id: string | undefined): string | null {
  const auditor = MOCK_AUDITORS.find((a) => a.auditor_id === auditor_id);
  if (!auditor) return null;
  const seq = (db.lastSeq[auditor.auditor_id] ?? 0) + 1;
  db.lastSeq[auditor.auditor_id] = seq;
  return `${auditor.code}-${String(seq).padStart(2, "0")}`;
}

const uuid = () => crypto.randomUUID();
const notFound = () => new ApiError(404, null, "리소스 없음", null);
const invalidState = (msg: string) => new ApiError(409, "INVALID_STATE_TRANSITION", msg, null);

type Scope = Pick<ActionItem, ScopeField>;

/** 요청문에서 범위 추출 (MOCK: 합성 데이터의 P-01 / L-2507 / CHG-2507 형식) */
function extractScope(text: string): Scope {
  const pick = (re: RegExp) => text.match(re)?.[0].toUpperCase() ?? null;
  return { product_code: pick(/\bP-\d+\b/i), lot_code: pick(/\bL-\d+\b/i), change_number: pick(/\bCHG-\d+\b/i) };
}

function extract(text: string): { title: string; description: string; evidence_type_codes: string[] }[] {
  const lower = text.toLowerCase();
  // 원문에 처음 나온 위치 순서로 정렬
  const firstIndex = (t: (typeof MOCK_EVIDENCE_TYPES)[number]) => Math.min(...t.keywords.map((k) => lower.indexOf(k)).filter((i) => i >= 0));
  const hits = MOCK_EVIDENCE_TYPES.filter((t) => t.keywords.some((k) => lower.includes(k))).sort((a, b) => firstIndex(a) - firstIndex(b));
  // 문서 요청이 아니면 추출 없음 (backend extraction과 같은 기준, docs/e2e-demo-scenario.md §4 X5)
  if (!hits.length) return [];
  return hits.map((t) => ({ title: `${t.label} 자료`, description: text, evidence_type_codes: [t.code] }));
}

/** backend master_data.departments_for와 같은 규칙: 매핑에 없는 코드·빈 목록 → QA */
function mapDepartments(codes: string[]) {
  const depts = departmentsOf(codes);
  return depts.length ? depts : [MOCK_FALLBACK_DEPARTMENT];
}

/**
 * Action Item 1개 = 부서 1개 (docs/proposal-assignment-front-room.md P1·P2 — PROPOSED).
 * 서로 다른 부서의 증빙이 섞이면 저장·확정하지 않고 새 Action Item으로 나누게 함.
 */
function assertOneDepartment(codes: string[]) {
  const depts = departmentsOf(codes);
  if (depts.length > 1) {
    throw new ApiError(422, "VALIDATION_ERROR", `다른 부서의 증빙이 섞여 있습니다 (${depts.map(departmentLabel).join(", ")}). 다른 부서 증빙은 새 Action Item으로 추가하세요`, null);
  }
}

export const mockServer = {
  listMessages: () => mockDelay([...db.messages]),

  sendMessage(author: string, text: string) {
    const m: MockMessage = { id: uuid(), author, text, created_at: new Date().toISOString() };
    db.messages.push(m);
    return mockDelay(m);
  },

  /** 실제 API 모드: 서버가 만든 감사 요청 ID를 이 브라우저의 대화 메시지에 붙임 (메시지 저장 API가 없어서) */
  linkMessage(message_id: string, audit_request_id: string) {
    const m = db.messages.find((x) => x.id === message_id);
    if (m) m.audit_request_id = audit_request_id;
  },

  /** GET /audit-sessions/{id}/auditors — 감사관 명단 */
  listAuditors: () => mockDelay([...MOCK_AUDITORS]),

  /** POST /audit-requests — 요청 등록 + Action Item DRAFT 추출 (감사관 필수, 번호는 서버가 붙임) */
  createAuditRequest(message_id: string, auditor_id: string) {
    const m = db.messages.find((x) => x.id === message_id);
    if (!m) throw notFound();
    if (!MOCK_AUDITORS.some((a) => a.auditor_id === auditor_id)) {
      throw new ApiError(422, "VALIDATION_ERROR", "이 감사 세션의 감사관이 아닙니다", null);
    }
    if (m.audit_request_id) throw invalidState("이미 감사 요청으로 등록된 메시지입니다");
    const audit_request_id = uuid();
    m.audit_request_id = audit_request_id;
    db.requestAuditor[audit_request_id] = auditor_id;
    const scope = extractScope(m.text);
    const items: ActionItem[] = extract(m.text).map((e) => ({
      id: uuid(),
      display_no: nextDisplayNo(auditor_id),
      status_changed_at: new Date().toISOString(),
      audit_session_id: MOCK_SESSION.audit_session_id,
      audit_request_id,
      ...e,
      ...scope,
      status: "DRAFT",
      department_codes: [],
      source: "LLM",
    }));
    db.actionItems.push(...items);
    return mockDelay({ audit_request_id, action_items: items }, 700);
  },

  listActionItems: () => mockDelay([...db.actionItems]),

  listPeople: () => mockDelay([...MOCK_ASSIGNMENT_PEOPLE]),

  /** POST /action-items/{id}/reassign — [MOCK] API 권한·상태 조건을 간단히 재현 */
  reassignActionItem(input: { id: string; new_assignee_id: string | null; reason: string; expected_row_version?: number }) {
    const actor = getCurrentActor();
    const item = db.actionItems.find((candidate) => candidate.id === input.id);
    if (!item) throw notFound();
    if (actor.role !== "ASSIGNEE" && actor.role !== "BACK_ROOM_LEAD") {
      throw new ApiError(403, "ROLE_NOT_ALLOWED", "담당자 또는 Back Room Lead만 담당자를 변경할 수 있습니다", null);
    }
    if (actor.role === "ASSIGNEE" && actor.actor_id !== item.assignee_id) {
      throw new ApiError(403, "NOT_ITEM_ASSIGNEE", "이 Action Item의 현재 담당자만 변경할 수 있습니다", null);
    }
    if (item.status !== "ASSIGNED" && item.status !== "COLLECTING") {
      throw new ApiError(409, "STATUS_NOT_REASSIGNABLE", "ASSIGNED·COLLECTING 상태에서만 담당자를 변경할 수 있습니다", null);
    }
    if (input.expected_row_version !== undefined && input.expected_row_version !== item.row_version) {
      throw new ApiError(409, "ROW_VERSION_CONFLICT", "최신 정보를 불러온 뒤 다시 시도해 주세요", null);
    }
    const reason = input.reason.trim();
    if (!reason || reason.length > 500) throw new ApiError(422, "VALIDATION_ERROR", "변경 사유는 필수이며 500자 이하여야 합니다", null);

    const currentAssignee = MOCK_ASSIGNMENT_PEOPLE.find((person) => person.person_id === item.assignee_id);
    const currentReviewer = MOCK_ASSIGNMENT_PEOPLE.find((person) => person.person_id === item.reviewer_id);
    let nextAssigneeId = input.new_assignee_id;

    if (actor.role === "BACK_ROOM_LEAD") {
      const assigneeInactive = !currentAssignee?.active;
      const reviewerInactive = !currentReviewer?.active;
      if (!assigneeInactive && !reviewerInactive) {
        throw new ApiError(409, "REASSIGNMENT_NOT_NEEDED", "담당자와 책임자가 활성 상태입니다", null);
      }
      if (!assigneeInactive) {
        if (nextAssigneeId && nextAssigneeId !== item.assignee_id) {
          throw new ApiError(422, "VALIDATION_ERROR", "담당자는 유지하고 책임자만 다시 지정할 수 있습니다", null);
        }
        nextAssigneeId = item.assignee_id ?? null;
      }
    } else if (!nextAssigneeId) {
      throw new ApiError(422, "VALIDATION_ERROR", "새 담당자를 선택해 주세요", null);
    }

    const nextAssignee = MOCK_ASSIGNMENT_PEOPLE.find((person) => person.person_id === nextAssigneeId);
    if (!nextAssignee || !nextAssignee.active || !nextAssignee.roles.includes("ASSIGNEE")) {
      throw new ApiError(422, "VALIDATION_ERROR", "활성 ASSIGNEE 인원을 선택해 주세요", null);
    }
    const reviewerOnlyRepair = actor.role === "BACK_ROOM_LEAD" && currentAssignee?.active === true && !currentReviewer?.active;
    if (nextAssignee.person_id === item.assignee_id && !reviewerOnlyRepair) {
      throw new ApiError(422, "VALIDATION_ERROR", "현재 담당자와 다른 인원을 선택해 주세요", null);
    }
    if (nextAssignee.department_code !== item.department_codes[0]) {
      throw new ApiError(422, "VALIDATION_ERROR", "같은 부서 담당자만 선택할 수 있습니다", null);
    }
    const reviewer = MOCK_ASSIGNMENT_PEOPLE.find((person) => person.person_id === nextAssignee.reviewer_id);
    if (!reviewer?.active || !reviewer.roles.includes("REVIEWER")) {
      throw new ApiError(422, "REVIEWER_UNAVAILABLE", "새 담당자의 등록 책임자를 지정할 수 없습니다", null);
    }

    const before = { assignee_id: item.assignee_id ?? null, reviewer_id: item.reviewer_id ?? null };
    item.assignee_id = nextAssignee.person_id;
    item.reviewer_id = reviewer.person_id;
    item.needs_reassignment = false;
    item.row_version = (item.row_version ?? 0) + 1;
    recordMockAssigneeChanged({
      action_item_id: item.id,
      audit_session_id: item.audit_session_id,
      actor,
      before,
      after: { assignee_id: item.assignee_id, reviewer_id: item.reviewer_id },
      reason,
      trigger: actor.role === "ASSIGNEE" ? "SELF" : "INACTIVE_REASSIGN",
      status: item.status,
    });
    return mockDelay(item, 400);
  },

  addManualActionItem(audit_request_id: string) {
    const item: ActionItem = {
      id: uuid(),
      display_no: nextDisplayNo(db.requestAuditor[audit_request_id]), // 같은 요청 감사관의 다음 번호
      status_changed_at: new Date().toISOString(),
      audit_session_id: MOCK_SESSION.audit_session_id,
      audit_request_id,
      title: "",
      description: "",
      evidence_type_codes: [],
      status: "DRAFT",
      department_codes: [],
      source: "MANUAL",
      product_code: null,
      lot_code: null,
      change_number: null,
    };
    db.actionItems.push(item);
    return mockDelay(item);
  },

  /** DRAFT일 때만 수정 가능 */
  updateActionItem(id: string, patch: Pick<ActionItem, "title" | "description" | "evidence_type_codes" | ScopeField>) {
    const i = db.actionItems.findIndex((x) => x.id === id);
    if (i < 0) throw notFound();
    if (db.actionItems[i].status !== "DRAFT") throw invalidState("확인된 Action Item은 수정할 수 없습니다");
    assertOneDepartment(patch.evidence_type_codes);
    db.actionItems[i] = { ...db.actionItems[i], ...patch };
    return mockDelay(db.actionItems[i]);
  },

  /** 확인 → CONFIRMED → 부서 매핑(1개) → ASSIGNED */
  confirmActionItem(id: string, unrestricted: ScopeField[]) {
    const i = db.actionItems.findIndex((x) => x.id === id);
    if (i < 0) throw notFound();
    const item = db.actionItems[i];
    if (item.status !== "DRAFT") throw invalidState("DRAFT 상태에서만 확인할 수 있습니다");
    if (!item.title.trim() || !item.evidence_type_codes.length) throw new ApiError(422, null, "제목과 증빙 유형이 필요합니다", null);
    assertOneDepartment(item.evidence_type_codes);
    // 범위 칸 검사 — backend state_machine._check_scope_on_confirm과 같은 규칙
    const unknown = unrestricted.filter((f) => !(SCOPE_FIELDS as readonly string[]).includes(f));
    if (unknown.length) throw invalidState(`범위 칸이 아닙니다: ${unknown}`);
    const conflict = unrestricted.filter((f) => item[f] !== null);
    if (conflict.length) throw invalidState(`값이 있는 칸은 '제한 없음'으로 확정할 수 없습니다: ${conflict}`);
    const missing = SCOPE_FIELDS.filter((f) => item[f] === null && !unrestricted.includes(f));
    if (missing.length) throw invalidState(`범위 칸이 비어 있습니다. 값을 넣거나 '제한 없음'을 명시하세요: ${missing}`);
    const department_codes = mapDepartments(item.evidence_type_codes);
    db.actionItems[i] = { ...item, department_codes, status: "ASSIGNED" }; // 부서는 항상 1개
    return mockDelay(db.actionItems[i], 400);
  },

};

export { evidenceLabel };
