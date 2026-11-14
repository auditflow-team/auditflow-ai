import { fixingIds } from "@/features/action-items/stage";
import { describe as group, expect, it } from "vitest";
import type { ActionItem } from "@/shared/contracts";
import type { AuditEvent } from "@/features/notifications/rules";
import { describe as describeEvent, FEED_EVENT_TYPES } from "./activity";
import {
  EMPTY_FILTERS,
  attentionTotals,
  auditorCodeOf,
  buildRows,
  countOpenTickets,
  filterRows,
  stageCounts,
  sortRows,
  type TicketLite,
} from "./logic";

const NOW = Date.parse("2026-11-09T03:00:00Z");
const ago = (min: number) => new Date(NOW - min * 60_000).toISOString();

const item = (id: string, over: Partial<ActionItem> = {}): ActionItem =>
  ({
    id,
    display_no: id,
    title: id,
    status: "COLLECTING",
    status_changed_at: ago(10),
    assignee_id: "val-1",
    reviewer_id: "qa-1",
    needs_reassignment: false,
    department_codes: ["VALIDATION"],
    evidence_type_codes: ["VALIDATION"],
    ...over,
  }) as ActionItem;

const ticket = (action_item_id: string, severity: string, status = "OPEN"): TicketLite => ({ action_item_id, severity, status });

group("Error 수 — 막힘(BLOCKING)과 경고(WARNING)를 나눠 셈", () => {
  it("열린 것만, 심각도별로", () => {
    const counts = countOpenTickets([
      ticket("A-01", "BLOCKING"),
      ticket("A-01", "WARNING"),
      ticket("A-01", "WARNING", "ASSIGNED"),
      ticket("A-01", "BLOCKING", "RESOLVED"), // 닫힘 → 세지 않음
      ticket("A-02", "BLOCKING", "REJECTED"),
    ]);
    expect(counts.get("A-01")).toEqual({ blocking: 1, warning: 2 });
    expect(counts.has("A-02")).toBe(false);
  });
});

group("요약 — 상태 파이프라인과 주의 3종", () => {
  const items = [
    item("A-01", { status_changed_at: ago(72) }), // 응답 지연
    item("A-02", { status: "ASSIGNED" }),
    item("A-03", { status: "DRAFT", assignee_id: null, reviewer_id: null, department_codes: [] }),
    item("B-01", { needs_reassignment: true }),
    item("B-02", { status: "SUBMITTED", status_changed_at: ago(200) }), // 자동 검증 중 → 지연 아님
  ];
  const tickets = [ticket("A-02", "BLOCKING")];

  // 2026-11-14: 상태 칸 = 화면 단계 7칸. 제출 전은 배정 완료, 열린 BLOCKING 오류가 있으면 보완 중
  it("단계 7칸 모두, 0건도 포함", () => {
    const counts = stageCounts(items, fixingIds([ticket("A-01", "BLOCKING")]));
    expect(counts.map((c) => c.stage)).toEqual(["확인 대기", "배정 완료", "보완 중", "검토 중", "QA 검토", "일정 수립 중", "감사 대기 중"]);
    expect(counts.map((c) => c.count)).toEqual([1, 2, 1, 1, 0, 0, 0]);
  });

  it("응답 지연은 Back Room 카드와 같은 1시간 기준", () => {
    expect(attentionTotals(buildRows(items, tickets, NOW))).toEqual({ reassign: 1, blocked: 1, delayed: 1 });
  });

  it("정렬: 재배정 → 막힘 → 지연 → 번호순", () => {
    expect(sortRows(buildRows(items, tickets, NOW)).map((r) => r.item.id)).toEqual(["B-01", "A-02", "A-01", "A-03", "B-02"]);
  });
});

group("필터 — 감사관 → 담당자 → status → 응답 지연", () => {
  const rows = buildRows(
    [
      item("A-01", { status_changed_at: ago(90) }),
      item("A-02", { assignee_id: "val-2", status: "ASSIGNED" }),
      item("B-01", { assignee_id: "val-2" }),
    ],
    [],
    NOW,
  );
  const ids = (f: Partial<typeof EMPTY_FILTERS>) => filterRows(rows, { ...EMPTY_FILTERS, ...f }).map((r) => r.item.id);

  it("감사관은 번호 앞글자", () => {
    expect(auditorCodeOf({ display_no: "B-12" })).toBe("B");
    expect(auditorCodeOf({ display_no: null })).toBeNull();
    expect(ids({ auditor: "A" })).toEqual(["A-01", "A-02"]);
  });

  it("담당자 · status · 응답 지연, 그리고 함께 쓰기", () => {
    expect(ids({ assignee: "val-2" })).toEqual(["A-02", "B-01"]);
    expect(ids({ status: "ASSIGNED" })).toEqual(["A-02"]);
    expect(ids({ delayedOnly: true })).toEqual(["A-01"]);
    expect(ids({ auditor: "B", assignee: "val-2" })).toEqual(["B-01"]);
    expect(ids({})).toEqual(["A-01", "A-02", "B-01"]);
  });
});

group("최근 활동 문구", () => {
  const ev = (event_type: string, payload: Record<string, unknown>, entity_id = "item-1"): AuditEvent => ({
    id: `e-${event_type}`,
    event_type,
    actor: { actor_id: "val-2", role: "ASSIGNEE", department_code: "VALIDATION" },
    audit_session_id: "s",
    entity_type: "action_item",
    entity_id,
    payload,
    occurred_at: "2026-11-09T02:42:00Z",
  });
  const labels = new Map([["item-1", "A-02"]]);
  const names = new Map([["val-1", "김도윤"], ["val-2", "정하은"]]);
  const text = (e: AuditEvent) => describeEvent(e, labels, names, "Asia/Seoul");

  it("시각·사람 이름·번호로 보여 줌", () => {
    const line = text(ev("ASSIGNEE_CHANGED", { before: { assignee_id: "val-2" }, after: { assignee_id: "val-1" } }));
    expect(line).toMatchObject({ time: "11:42", who: "정하은", text: "A-02 담당자 변경 정하은 → 김도윤", actionItemId: "item-1" });
    expect(text(ev("QA_REVIEW_DECIDED", { decision: "APPROVED" })).text).toBe("A-02 책임자 승인 → 감사 대기");
    expect(text(ev("QA_REVIEW_DECIDED", { decision: "REJECTED" })).text).toBe("A-02 책임자 반려");
    expect(text(ev("ERROR_TICKET_CREATED", { error_code: "WRONG_VERSION" })).text).toBe("A-02 Error 생성 (WRONG_VERSION)");
  });

  it("모르는 사람·Action Item은 ID나 기본 문구로", () => {
    const line = text(ev("DEPARTMENT_ASSIGNED", { assignee_id: "ghost-1" }, "other"));
    expect(line.text).toBe("Action Item ghost-1 담당으로 배정");
  });

  it("세부 기록(문서 열람·검색)은 피드에 넣지 않음", () => {
    expect(FEED_EVENT_TYPES).not.toContain("DOCUMENT_VIEWED");
    expect(FEED_EVENT_TYPES).not.toContain("SEARCH_EXECUTED");
  });
});

group("최근 활동 — Front Room 결과·감사 종료·ZIP", () => {
  const ev = (event_type: string, payload: Record<string, unknown>, entity_type = "action_item"): AuditEvent => ({
    id: `e-${event_type}`, event_type, actor: { actor_id: "scribe-1", role: "SCRIBE", department_code: null },
    audit_session_id: "s", entity_type, entity_id: "item-1", payload, occurred_at: "2026-11-10T02:42:00Z",
  });
  const text = (e: AuditEvent) => describeEvent(e, new Map([["item-1", "A-01"]]), new Map(), "Asia/Seoul").text;

  it("피드에 넣고 문구로 보여 줌", () => {
    expect(FEED_EVENT_TYPES).toContain("FRONT_ROOM_RESULT_RECORDED");
    expect(text(ev("FRONT_ROOM_RESULT_RECORDED", { result: "PASS" }))).toBe("A-01 Front Room 결과 Pass");
    expect(text(ev("FRONT_ROOM_RESULT_RECORDED", { result: "IN_FRONT_ROOM" }))).toBe("A-01 Front Room 결과 대응 중");
    // 2026-11-14: 감사 완료 · Fail 구분 (기존 기대값은 그대로, 추가만)
    expect(text(ev("FRONT_ROOM_RESULT_RECORDED", { result: "AUDITED" }))).toBe("A-01 Front Room 결과 감사 완료");
    expect(text(ev("FRONT_ROOM_RESULT_RECORDED", { result: "FAIL", fail_severity: "MAJOR" }))).toBe("A-01 Front Room 결과 Fail – Major");
    expect(text(ev("FRONT_ROOM_RESULT_RECORDED", { result: "FAIL", fail_severity: null }))).toBe("A-01 Front Room 결과 Fail");
    expect(text(ev("AUDIT_SESSION_CLOSED", {}, "audit_session"))).toBe("QA Head 감사 종료");
    expect(text(ev("EXPORT_COMPLETED", { included: [{}, {}] }, "audit_session"))).toBe("ZIP Export (문서 2건)");
  });
});
