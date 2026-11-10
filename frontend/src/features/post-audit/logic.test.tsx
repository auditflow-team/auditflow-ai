import { describe, expect, it } from "vitest";
import type { ActionItem } from "@/shared/contracts";
import { closeBody, closedInfoOf, hasIncomplete, incompletePreview } from "./logic";

const item = (id: string, display_no: string | null, status: ActionItem["status"]) => ({ id, display_no, status, title: id }) as ActionItem;

describe("감사 종료 — 미완료 미리 보기 (판단은 서버)", () => {
  const items = [item("x", "A-10", "AUDIT_READY"), item("y", "B-01", "QA_REVIEW"), item("z", "A-02", "DRAFT"), item("w", null, "COLLECTING")];

  it("미완료 = AUDIT_READY가 아닌 건(번호순, 번호 없으면 뒤) + 열린 Error", () => {
    const p = incompletePreview(items, [
      { action_item_id: "y", severity: "BLOCKING", status: "OPEN" },
      { action_item_id: "y", severity: "WARNING", status: "RESOLVED" },
    ]);
    expect(p.items.map((i) => i.display_no)).toEqual(["A-02", "B-01", null]);
    expect(p.openTicketCount).toBe(1);
    expect(hasIncomplete(p)).toBe(true);
  });

  it("미완료가 있으면 확인 + 사유 필수, 없으면 그냥 종료", () => {
    const some = incompletePreview(items, []);
    expect(closeBody(some, "  ")).toEqual({ error: "미완료가 있어 종료 사유가 필요합니다" });
    expect(closeBody(some, " 일정 종료 ")).toEqual({ acknowledge_incomplete: true, reason: "일정 종료" });
    const none = incompletePreview([item("x", "A-01", "AUDIT_READY")], []);
    expect(closeBody(none, "")).toEqual({ acknowledge_incomplete: false, reason: null });
  });

  it("종료 기록(AUDIT_SESSION_CLOSED)에서 누가·언제·사유·미완료 수", () => {
    expect(closedInfoOf(undefined)).toBeNull();
    expect(
      closedInfoOf({ actor: { actor_id: "head-1" }, occurred_at: "2026-11-10T08:00:00Z", payload: { incomplete: [{}, {}], reason: "일정 종료" } }),
    ).toEqual({ closed_by: "head-1", closed_at: "2026-11-10T08:00:00Z", reason: "일정 종료", incomplete_count: 2 });
  });
});
