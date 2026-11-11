import { describe, expect, it } from "vitest";
import type { ActionItem } from "@/shared/contracts";
import { presentQueue } from "./presentQueue";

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

  it("'다음' = 끝나지 않은 일정 중 가장 이른 것", () => {
    expect(presentQueue(items, slots, Date.parse("2026-11-11T01:30:00Z")).ready.map((r) => r.next)).toEqual([true, false, false]);
    expect(presentQueue(items, slots, Date.parse("2026-11-11T02:30:00Z")).ready.map((r) => r.next)).toEqual([false, true, false]);
    expect(presentQueue(items, slots, Date.parse("2026-11-11T04:00:00Z")).ready.some((r) => r.next)).toBe(false);
  });
});
