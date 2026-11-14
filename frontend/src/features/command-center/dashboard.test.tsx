import { describe, expect, it } from "vitest";
import { ACTION_ITEM_STATUSES } from "@/shared/contracts";
import { ERROR_REASON_LABEL } from "@/features/back-room/logic";
import { ERROR_REASON_HELP, STATUS_HELP, errorSummary, resultSummary } from "./dashboard";

describe("Command Center 대시보드", () => {
  it("상태 7개 · 사유 7개 모두 설명이 있음", () => {
    for (const s of ACTION_ITEM_STATUSES) expect(STATUS_HELP[s]).toBeTruthy();
    for (const c of Object.keys(ERROR_REASON_LABEL)) expect(ERROR_REASON_HELP[c]).toBeTruthy();
  });

  const t = (id: string, action_item_id: string, error_code: string, status = "OPEN", severity = "BLOCKING") =>
    ({ id, action_item_id, error_code, status, severity, created_at: `2026-11-11T01:0${id.length}:00Z` });

  it("Error item: 한 건 = 대표 사유 1개로만 셈 → 사유별 합계 = 건수, 사유는 7가지 모두 정해진 순서로 (0건 포함) (2026-11-12)", () => {
    const s = errorSummary([
      t("a1", "a", "WRONG_VERSION"),
      t("a2", "a", "UNAPPROVED", "FIX_IN_PROGRESS"), // 같은 건 a → 대표는 구버전(사유 순서 먼저) 하나만
      t("b1", "b", "WRONG_VERSION", "ASSIGNED"),
      t("c1", "c", "DOC_MISSING", "RESOLVED"), // 닫힘 → 세지 않음
      t("d1", "d", "OTHER"),
      t("e1", "e", "POTENTIAL_GAP", "OPEN", "WARNING"),
      t("e2", "e", "POTENTIAL_GAP", "OPEN", "WARNING"), // 확인 필요 2개라도 한 건
    ]);
    expect(s.items).toBe(4); // a, b, d, e
    expect(s.openTickets).toBe(6);
    expect(s.reasons.map((r) => [r.label, r.count])).toEqual([
      ["누락", 0],
      ["구버전", 2],
      ["범위 불일치", 0],
      ["미승인", 0],
      ["공개 제한", 0],
      ["확인 필요", 1],
      ["ETC", 1],
    ]);
    expect(s.reasons.reduce((n, r) => n + r.count, 0)).toBe(s.items);
  });

  it("목록에 없는 코드는 이름 그대로 뒤에 붙임", () => {
    const s = errorSummary([t("x", "a", "NEW_CODE")]);
    expect(s.reasons.at(-1)).toMatchObject({ code: "NEW_CODE", label: "NEW_CODE", count: 1 });
    expect(s.reasons).toHaveLength(8);
  });

  // 2026-11-14 피드백으로 바꿈: Post-Audit에서 Major/Minor를 고를 수 있게 되어 minor·major가 null(미구현) → 실제 건수
  it("Front Room 결과: 감사 완료 = 감사 완료 표시 + Pass + Fail, Fail은 Considering·Minor·Major로 나눔 (기록 없음 제외)", () => {
    const latest = new Map([
      ["a", "PASS" as const],
      ["b", "FAIL_CONSIDERING" as const],
      ["c", null],
      ["d", "PASS" as const],
      ["e", "AUDITED" as const],
      ["f", "FAIL_MAJOR" as const],
      ["g", "FAIL_MINOR" as const],
    ]);
    expect(resultSummary(latest)).toEqual({ done: 6, pass: 2, fail: 3, considering: 1, minor: 1, major: 1 });
    expect(resultSummary(new Map()).done).toBe(0);
  });
});
