import { describe, expect, it } from "vitest";
import type { ActionItem } from "@/shared/contracts";
import { closeBody, closedInfoOf, exportLineOf, fileNameFromDisposition, hasIncomplete, incompletePreview, resultPending } from "./logic";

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

describe("ZIP Export — 파일 이름·기록 한 줄", () => {
  it("Content-Disposition에서 파일 이름 (filename* 우선)", () => {
    expect(fileNameFromDisposition(`attachment; filename="AuditFlow_A.zip"; filename*=UTF-8''AuditFlow_%EA%B0%90.zip`)).toBe("AuditFlow_감.zip");
    expect(fileNameFromDisposition(`attachment; filename="AuditFlow_A.zip"`)).toBe("AuditFlow_A.zip");
    expect(fileNameFromDisposition(null)).toBe("AuditFlow_export.zip");
  });

  it("완료는 문서·파일 수, 막힘은 사유", () => {
    const base = { actor: { actor_id: "head-1" }, occurred_at: "2026-11-10T06:30:00Z" };
    expect(exportLineOf({ ...base, event_type: "EXPORT_COMPLETED", payload: { included: [{}, {}], placements: [{}, {}, {}] } })).toEqual({
      ok: true, at: base.occurred_at, who: "head-1", text: "문서 2건 (파일 3개)",
    });
    expect(exportLineOf({ ...base, event_type: "EXPORT_BLOCKED", payload: { reason: "NOTHING_TO_EXPORT" } }).text).toBe("막힘 — Release Gate를 통과한 문서 없음");
    expect(exportLineOf({ ...base, event_type: "EXPORT_BLOCKED", payload: {} }).ok).toBe(false);
  });
});

describe("감사 종료 — 결과 미처리 (2026-11-14 화면 피드백)", () => {
  it("감사 대기 건 중 기록 없음 · 감사 완료만 · 분류 전 Fail을 번호순으로, Pass·Major·Minor는 제외", () => {
    const items = [item("p", "A-03", "AUDIT_READY"), item("q", "A-01", "AUDIT_READY"), item("r", "A-02", "AUDIT_READY"), item("s", "A-04", "AUDIT_READY"), item("t", "A-05", "QA_REVIEW")];
    const outcomes = new Map([
      ["p", "AUDITED" as const],
      ["r", "FAIL_CONSIDERING" as const],
      ["s", "FAIL_MAJOR" as const],
    ]);
    expect(resultPending(items, outcomes).map((x) => [x.item.display_no, x.reason])).toEqual([
      ["A-01", "NO_RESULT"],
      ["A-02", "FAIL_UNCLASSIFIED"],
      ["A-03", "AUDITED_ONLY"],
    ]);
  });
});
