import { describe, expect, it } from "vitest";
import { latestByItem, type FrontRoomResult } from "./results";

const row = (id: string, action_item_id: string, result: FrontRoomResult["result"], at: string): FrontRoomResult => ({
  id, audit_session_id: "s", action_item_id, result, memo: null, recorded_by: "scribe-1", recorded_at: at,
});

describe("Front Room 결과 — 건별 현재 값 = 가장 최근 기록 (이력은 덮어쓰지 않음)", () => {
  it("순서와 상관없이 가장 늦은 기록", () => {
    const m = latestByItem([
      row("1", "a", "IN_FRONT_ROOM", "2026-11-10T02:00:00Z"),
      row("2", "a", "PASS", "2026-11-10T02:10:00Z"),
      row("3", "b", "FAIL", "2026-11-10T02:05:00Z"),
      row("4", "a", "FAIL", "2026-11-10T01:00:00Z"),
    ]);
    expect(m.get("a")?.result).toBe("PASS");
    expect(m.get("b")?.result).toBe("FAIL");
    expect(m.has("c")).toBe(false);
  });
});
