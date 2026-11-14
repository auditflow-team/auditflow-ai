import { describe, expect, it } from "vitest";
import type { ActionItem } from "@/shared/contracts";
import { downloadName, filterPresent, presentQueue } from "./presentQueue";

const item = (id: string, display_no: string, status: string) => ({ id, display_no, status }) as unknown as ActionItem;
const slot = (action_item_id: string, starts: string, ends: string, status = "CONFIRMED") =>
  ({ id: `s-${action_item_id}`, auditor_id: "a", kind: "ACTION_ITEM", action_item_id, starts_at: starts, ends_at: ends, status });

describe("문서 제시 — 건 순서", () => {
  const items = [item("1", "A-01", "AUDIT_READY"), item("2", "A-02", "QA_REVIEW"), item("3", "A-03", "AUDIT_READY"), item("4", "B-01", "AUDIT_READY")];
  const slots = [
    slot("3", "2026-11-11T02:00:00Z", "2026-11-11T02:10:00Z"),
    slot("1", "2026-11-11T03:00:00Z", "2026-11-11T03:10:00Z"),
    slot("4", "2026-11-11T01:00:00Z", "2026-11-11T01:10:00Z", "CANCELLED"), // 취소된 일정은 없는 것으로
  ];

  it("감사 대기 건만 위에, 일정 시각 순 → 일정 없는 건 번호순. 나머지는 아직 제시 불가", () => {
    const q = presentQueue(items, slots, Date.parse("2026-11-11T01:30:00Z"));
    expect(q.ready.map((r) => r.item.display_no)).toEqual(["A-03", "A-01", "B-01"]);
    expect(q.ready.map((r) => !!r.slot)).toEqual([true, true, false]);
    expect(q.notReady.map((i) => i.display_no)).toEqual(["A-02"]);
  });

  it("QA 승인 전 감사 대기 건은 아직 제시 불가 (2026-11-14, ADR-020)", () => {
    const q = presentQueue([...items, { ...item("5", "A-04", "AUDIT_READY"), qa_approved: false }], slots, Date.parse("2026-11-11T01:30:00Z"));
    expect(q.notReady.map((i) => i.display_no)).toEqual(["A-02", "A-04"]);
  });

  it("'다음' = 끝나지 않은 일정 중 가장 이른 것", () => {
    expect(presentQueue(items, slots, Date.parse("2026-11-11T01:30:00Z")).ready.map((r) => r.next)).toEqual([true, false, false]);
    expect(presentQueue(items, slots, Date.parse("2026-11-11T02:30:00Z")).ready.map((r) => r.next)).toEqual([false, true, false]);
    expect(presentQueue(items, slots, Date.parse("2026-11-11T04:00:00Z")).ready.some((r) => r.next)).toBe(false);
  });
});

describe("문서 제시 — 필터 · 파일 이름", () => {
  const row = (display_no: string, title: string, assignee_id: string) => ({ item: { id: display_no, display_no, title, assignee_id } as unknown as ActionItem, slot: null, next: false });
  const rows = [row("A-01", "Validation Report", "p1"), row("A-02", "Stability Test", "p2"), row("B-01", "Change Control", "p1")];

  it("감사관 · 담당자 · 검색어(번호·제목, 대소문자 무시)를 모두 만족하는 건만", () => {
    expect(filterPresent(rows, { auditor: "A", assignee: null, q: "" }).map((r) => r.item.display_no)).toEqual(["A-01", "A-02"]);
    expect(filterPresent(rows, { auditor: null, assignee: "p1", q: "" }).map((r) => r.item.display_no)).toEqual(["A-01", "B-01"]);
    expect(filterPresent(rows, { auditor: "A", assignee: "p1", q: "valid" }).map((r) => r.item.display_no)).toEqual(["A-01"]);
    expect(filterPresent(rows, { auditor: null, assignee: null, q: "b-01" }).map((r) => r.item.display_no)).toEqual(["B-01"]);
  });

  it("내려받을 파일 이름", () => {
    expect(downloadName("A-01", "VR-0412 Validation Report", "v2.0")).toBe("A-01_VR-0412_Validation_Report_v2.0.pdf");
    expect(downloadName(null, "a/b:c", "v1")).toBe("a_b_c_v1.pdf");
  });
});
