import { describe, expect, it } from "vitest";
import { ACTION_ITEM_STATUSES } from "@/shared/contracts";
import { ERROR_REASON_LABEL } from "@/features/back-room/logic";
import { ERROR_REASON_HELP, STATUS_HELP, errorSummary, resultSummary } from "./dashboard";

describe("Command Center 대시보드", () => {
  it("상태 7개 · 사유 7개 모두 설명이 있음", () => {
    for (const s of ACTION_ITEM_STATUSES) expect(STATUS_HELP[s]).toBeTruthy();
    for (const c of Object.keys(ERROR_REASON_LABEL)) expect(ERROR_REASON_HELP[c]).toBeTruthy();
  });

  it("Error item: 열린 Error가 있는 건을 한 번씩, 사유는 7가지 모두 정해진 순서로 (0건 포함)", () => {
    const s = errorSummary([
      { action_item_id: "a", error_code: "WRONG_VERSION", status: "OPEN" },
      { action_item_id: "a", error_code: "UNAPPROVED", status: "FIX_IN_PROGRESS" },
      { action_item_id: "b", error_code: "WRONG_VERSION", status: "ASSIGNED" },
      { action_item_id: "c", error_code: "DOC_MISSING", status: "RESOLVED" }, // 닫힘 → 세지 않음
      { action_item_id: "d", error_code: "OTHER", status: "OPEN" },
    ]);
    expect(s.items).toBe(3); // a, b, d
    expect(s.openTickets).toBe(4);
    expect(s.reasons.map((r) => [r.label, r.count])).toEqual([
      ["누락", 0],
      ["구버전", 2],
      ["범위 불일치", 0],
      ["미승인", 1],
      ["공개 제한", 0],
      ["확인 필요", 0],
      ["ETC", 1],
    ]);
  });

  it("목록에 없는 코드는 이름 그대로 뒤에 붙임", () => {
    const s = errorSummary([{ action_item_id: "a", error_code: "NEW_CODE", status: "OPEN" }]);
    expect(s.reasons.at(-1)).toMatchObject({ code: "NEW_CODE", label: "NEW_CODE", count: 1 });
    expect(s.reasons).toHaveLength(8);
  });

  it("Front Room 결과: 감사 완료 = Pass + Fail (대응 중 제외), Fail은 아직 모두 Considering, Minor·Major는 미구현(null)", () => {
    const latest = new Map([
      ["a", "PASS" as const],
      ["b", "FAIL" as const],
      ["c", "IN_FRONT_ROOM" as const],
      ["d", "PASS" as const],
    ]);
    expect(resultSummary(latest)).toEqual({ done: 3, pass: 2, fail: 1, considering: 1, minor: null, major: null });
    expect(resultSummary(new Map()).done).toBe(0);
  });
});
