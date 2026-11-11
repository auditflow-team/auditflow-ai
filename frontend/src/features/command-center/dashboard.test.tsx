import { describe, expect, it } from "vitest";
import { ACTION_ITEM_STATUSES } from "@/shared/contracts";
import { FRONT_ROOM_FAIL_REASON, STATUS_HELP, failSummary } from "./dashboard";

describe("Command Center 대시보드", () => {
  it("상태 7개 모두 설명이 있음", () => {
    for (const s of ACTION_ITEM_STATUSES) expect(STATUS_HELP[s]).toBeTruthy();
  });

  it("Fail item: 열린 Error 건 + Front Room Fail 건을 한 번씩, 사유는 많은 순", () => {
    const tickets = [
      { action_item_id: "a", error_code: "WRONG_VERSION", status: "OPEN" },
      { action_item_id: "a", error_code: "UNAPPROVED", status: "FIX_IN_PROGRESS" },
      { action_item_id: "b", error_code: "WRONG_VERSION", status: "ASSIGNED" },
      { action_item_id: "c", error_code: "DOC_MISSING", status: "RESOLVED" }, // 닫힘 → 세지 않음
      { action_item_id: "d", error_code: "OTHER", status: "OPEN" },
    ];
    const last = new Map([
      ["b", "FAIL" as const], // Error도 있고 Fail도 → 건수는 한 번
      ["e", "FAIL" as const],
      ["f", "PASS" as const],
    ]);
    const s = failSummary(tickets, last);
    expect(s.items).toBe(4); // a, b, d, e
    expect(s.openTickets).toBe(4);
    expect(s.frontRoomFail).toBe(2);
    expect(s.reasons).toEqual([
      { reason: "구버전", count: 2 },
      { reason: FRONT_ROOM_FAIL_REASON, count: 2 },
      { reason: "미승인", count: 1 }, // 같은 수면 한국어 정렬 (한글 → 영문)
      { reason: "ETC", count: 1 },
    ]);
  });

  it("아무것도 없으면 0", () => {
    expect(failSummary([], new Map())).toEqual({ items: 0, openTickets: 0, frontRoomFail: 0, reasons: [] });
  });
});
