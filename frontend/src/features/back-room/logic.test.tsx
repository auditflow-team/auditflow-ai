import { describe, expect, it } from "vitest";
import type { ActionItem, ActorContext } from "@/shared/contracts";
import {
  suggestedQuery,
  EMPTY_ERROR_FILTERS,
  EMPTY_ITEM_FILTERS,
  auditorCodes,
  buildErrorRows,
  errorKind,
  filterErrorRows,
  filterItems,
  formatResponse,
  responseOf,
  sortItems,
  whoActs,
  workModeOf,
  type ItemFilters,
  type TicketLike,
} from "./logic";

const NOW = Date.parse("2026-11-11T02:00:00Z");
const ago = (min: number) => new Date(NOW - min * 60_000).toISOString();
const me: ActorContext = { actor_id: "val-1", role: "ASSIGNEE", department_code: "VALIDATION" };

const item = (no: string, over: Partial<ActionItem> = {}): ActionItem =>
  ({
    id: no,
    display_no: no,
    title: no,
    status: "COLLECTING",
    status_changed_at: ago(10),
    assignee_id: "val-1",
    reviewer_id: "qa-1",
    needs_reassignment: false,
    department_codes: ["VALIDATION"],
    ...over,
  }) as ActionItem;

const ticket = (id: string, over: Partial<TicketLike> = {}): TicketLike => ({
  id,
  action_item_id: "A-01",
  error_code: "WRONG_VERSION",
  severity: "BLOCKING",
  status: "OPEN",
  message: "규칙 메시지",
  created_at: "2026-11-11T01:00:00Z",
  created_stage: null,
  created_by: null,
  ticket_reason: null,
  ...over,
});

describe("Action Item 탭", () => {
  it("Response 지연 순: 사람이 움직일 상태를 오래된 순 → 그 밖 → 배정 전", () => {
    const list = [
      item("A-01", { status: "AUDIT_READY", status_changed_at: ago(300) }),
      item("A-02", { status: "QA_REVIEW", status_changed_at: ago(25) }),
      item("A-03", { status: "COLLECTING", status_changed_at: ago(72) }),
      item("B-02", { status: "ASSIGNED", status_changed_at: ago(41) }),
      item("B-03", { status: "DRAFT", status_changed_at: ago(999) }),
      item("B-04", { status: "COLLECTING", status_changed_at: undefined }),
    ];
    expect(sortItems(list, "RESPONSE", me, NOW).map((i) => i.id)).toEqual(["A-03", "B-02", "A-02", "B-04", "A-01", "B-03"]);
  });

  it("같은 시간이면 번호순, MINE은 기존 내 담당 먼저 규칙", () => {
    const list = [item("A-10", { status_changed_at: ago(5) }), item("A-2", { status_changed_at: ago(5) })];
    expect(sortItems(list, "RESPONSE", me, NOW).map((i) => i.id)).toEqual(["A-2", "A-10"]);
    const mine = [item("X", { assignee_id: "val-2" }), item("Y", { assignee_id: "val-1" })];
    expect(sortItems(mine, "MINE", me, NOW).map((i) => i.id)).toEqual(["Y", "X"]);
  });

  it("필터: 감사관(번호 앞글자) · 담당자 · Status · Front Room Fail", () => {
    const list = [item("A-01"), item("B-01", { assignee_id: "qa-2" }), item("A-02", { status: "AUDIT_READY" })];
    expect(filterItems(list, { ...EMPTY_ITEM_FILTERS, auditor: "A" }).map((i) => i.id)).toEqual(["A-01", "A-02"]);
    expect(filterItems(list, { ...EMPTY_ITEM_FILTERS, assignee: "qa-2" }).map((i) => i.id)).toEqual(["B-01"]);
    // Status = 화면 단계 이름 (2026-11-13): AUDIT_READY는 QA 승인 전이면 'QA 검토'
    expect(filterItems(list, { ...EMPTY_ITEM_FILTERS, status: "QA 검토" }).map((i) => i.id)).toEqual(["A-02"]);
    // 2026-11-14: 제출 전 COLLECTING은 배정 완료, 열린 BLOCKING 오류가 있으면 보완 중
    expect(filterItems(list, { ...EMPTY_ITEM_FILTERS, status: "배정 완료" }).map((i) => i.id)).toEqual(["A-01", "B-01"]);
    expect(filterItems(list, { ...EMPTY_ITEM_FILTERS, status: "보완 중" }, new Map(), new Set(["B-01"])).map((i) => i.id)).toEqual(["B-01"]);
    // QA 승인 뒤: 일정 없으면 '일정 수립 중', 있으면 '감사 대기 중', Front Room 결과가 있으면 Pass/Fail
    const ready = [item("A-03", { status: "AUDIT_READY", qa_approved: true }), item("A-04", { status: "AUDIT_READY", qa_approved: true, scheduled: true }),
      item("A-05", { status: "AUDIT_READY", qa_approved: true, scheduled: true })]; // prettier-ignore
    const results = new Map([["A-05", "FAIL"], ["A-02", "FAIL"]]);
    const by = (status: ItemFilters["status"]) => filterItems(ready, { ...EMPTY_ITEM_FILTERS, status }, results).map((i) => i.id);
    expect([by("일정 수립 중"), by("감사 대기 중"), by("Fail")]).toEqual([["A-03"], ["A-04"], ["A-05"]]);
    expect(auditorCodes([...list, item("C", { display_no: null })])).toEqual(["A", "B"]);
  });

  it("Response 표시: 1시간 넘으면 빨간불은 사람이 움직일 상태만", () => {
    expect(formatResponse(null)).toBe("—");
    expect(formatResponse(0)).toBe("방금");
    expect(formatResponse(41)).toBe("41분");
    expect(formatResponse(72)).toBe("1시간 12분");
    expect(formatResponse(120)).toBe("2시간");
    expect(responseOf(item("A", { status_changed_at: ago(72) }), NOW)).toEqual({ text: "1시간 12분", overdue: true });
    expect(responseOf(item("A", { status: "AUDIT_READY", status_changed_at: ago(72) }), NOW).overdue).toBe(false);
  });
});

describe("Error 탭", () => {
  it("종류: 규칙 검증 / 책임자 반려 / 문제 보고", () => {
    expect(errorKind({ error_code: "UNAPPROVED", created_stage: null })).toBe("RULE");
    expect(errorKind({ error_code: "OTHER", created_stage: "REVIEWER" })).toBe("REVIEWER");
    expect(errorKind({ error_code: "OTHER", created_stage: "ASSIGNEE" })).toBe("ASSIGNEE");
  });

  it("열린 티켓만 오래된 순, 건과 연결, 사람이 적은 사유를 detail로", () => {
    const rows = buildErrorRows(
      [
        ticket("t2", { action_item_id: "A-02", created_at: "2026-11-11T01:30:00Z", error_code: "OTHER", created_stage: "REVIEWER", created_by: "qa-1", ticket_reason: "기간 6개월 ≠ 12개월" }),
        ticket("t1"),
        ticket("t3", { status: "RESOLVED" }),
        ticket("t4", { action_item_id: "ZZ", created_at: "2026-11-11T01:40:00Z" }),
      ],
      [item("A-01"), item("A-02")],
    );
    expect(rows.map((r) => r.ticket.id)).toEqual(["t1", "t2", "t4"]);
    expect(rows[0]).toMatchObject({ kind: "RULE", reason: "구버전", detail: "규칙 메시지", ticketCount: 1 });
    expect(rows[1]).toMatchObject({ kind: "REVIEWER", reason: "ETC", detail: "기간 6개월 ≠ 12개월" });
    expect(rows[0].item?.id).toBe("A-01");
    expect(rows[2].item).toBeUndefined();
  });

  it("한 건 = 한 줄, 대표 사유 1개: 막는 것 먼저 → 사유 순서 → 먼저 생긴 것, 나머지 사유는 detail에 (2026-11-12)", () => {
    const rows = buildErrorRows(
      [
        ticket("gap1", { error_code: "POTENTIAL_GAP", severity: "WARNING", created_at: "2026-11-11T00:50:00Z", message: "확인 1" }),
        ticket("gap2", { error_code: "POTENTIAL_GAP", severity: "WARNING", message: "확인 2" }),
        ticket("miss", { error_code: "DOC_MISSING", created_at: "2026-11-11T01:10:00Z", message: "원자료 누락" }),
      ],
      [item("A-01")],
    );
    expect(rows).toHaveLength(1);
    expect(rows[0]).toMatchObject({ reason: "누락", ticketCount: 3 });
    expect(rows[0].detail).toBe("[누락] 원자료 누락 / [확인 필요] 확인 1 / [확인 필요] 확인 2");
    const warnOnly = buildErrorRows([ticket("g1", { error_code: "POTENTIAL_GAP", severity: "WARNING" }), ticket("g2", { error_code: "POTENTIAL_GAP", severity: "WARNING" })], [item("A-01")]);
    expect(warnOnly.map((r) => [r.reason, r.ticketCount])).toEqual([["확인 필요", 2]]);
  });

  it("필터: 종류 · 만든 사람 · 사유", () => {
    const rows = buildErrorRows(
      [ticket("t1"), ticket("t2", { action_item_id: "A-02", error_code: "OTHER", created_stage: "REVIEWER", created_by: "qa-1" }),
       ticket("t3", { action_item_id: "A-03", error_code: "SCOPE_MISMATCH" })],
      [item("A-01"), item("A-02"), item("A-03")],
    );
    expect(filterErrorRows(rows, { ...EMPTY_ERROR_FILTERS, kind: "RULE" }).map((r) => r.ticket.id)).toEqual(["t1", "t3"]);
    expect(filterErrorRows(rows, { ...EMPTY_ERROR_FILTERS, by: "qa-1" }).map((r) => r.ticket.id)).toEqual(["t2"]);
    expect(filterErrorRows(rows, { ...EMPTY_ERROR_FILTERS, reason: "범위 불일치" }).map((r) => r.ticket.id)).toEqual(["t3"]);
  });
});

describe("작업 창", () => {
  it("상태 → 작업 종류, Error 탭에서 고르면 보완", () => {
    expect(workModeOf({ status: "ASSIGNED" }, false)).toBe("COLLECT");
    expect(workModeOf({ status: "COLLECTING" }, false)).toBe("COLLECT");
    expect(workModeOf({ status: "QA_REVIEW" }, false)).toBe("REVIEW");
    expect(workModeOf({ status: "AUDIT_READY" }, false)).toBe("RELEASE");
    expect(workModeOf({ status: "SUBMITTED" }, false)).toBe("VALIDATING");
    expect(workModeOf({ status: "DRAFT" }, false)).toBe("PRE_ASSIGNMENT");
    expect(workModeOf({ status: "COLLECTING" }, true)).toBe("FIX");
  });

  it("진행할 사람: 그 건 담당자·책임자 본인, 공개 승인은 QA 역할", () => {
    const i = item("A-01");
    expect(whoActs(i, "COLLECT", me)).toEqual({ role: "ASSIGNEE", person: "val-1", canAct: true });
    expect(whoActs(i, "COLLECT", { ...me, actor_id: "val-2" }).canAct).toBe(false);
    expect(whoActs(i, "REVIEW", { actor_id: "qa-1", role: "REVIEWER", department_code: "QA" }).canAct).toBe(true);
    expect(whoActs(i, "REVIEW", { actor_id: "qa-1", role: "QA", department_code: "QA" }).canAct).toBe(false);
    expect(whoActs(i, "RELEASE", { actor_id: "head-1", role: "QA", department_code: "QA" })).toEqual({ role: "QA", person: null, canAct: true });
    expect(whoActs(i, "VALIDATING", me).canAct).toBe(false);
  });
});

describe("관련 문서 Top 5 추천 검색어", () => {
  it("제목 구분자를 띄어쓰기로, 변경번호(없으면 Lot)를 붙임", () => {
    expect(suggestedQuery({ title: "Deviation·CAPA", change_number: "CHG-2507", lot_code: "L-2507" })).toBe("Deviation CAPA CHG-2507");
    expect(suggestedQuery({ title: "Stability Test", change_number: null, lot_code: "L-2507" })).toBe("Stability Test L-2507");
    expect(suggestedQuery({ title: "Validation Report", change_number: null, lot_code: null })).toBe("Validation Report");
  });
});
