import { describe, expect, it } from "vitest";
import type { ActionItem, ActionItemStatus, ActorContext } from "@/shared/contracts";
import { MOCK_PEOPLE_REGISTRY } from "@/mocks/people.mock";
import { elapsedMinutes, formatElapsed, isMine, isOverdue, reassignMode, sortForActor } from "./cardLogic";
import { personName, reassignCandidates } from "./people";

const NOW = Date.parse("2026-11-09T03:00:00Z");
const ago = (min: number) => new Date(NOW - min * 60_000).toISOString();
const me = (actor_id: string, role: string): ActorContext => ({ actor_id, role, department_code: null });

type Card = Pick<ActionItem, "id" | "status" | "status_changed_at" | "assignee_id" | "reviewer_id" | "needs_reassignment" | "department_codes">;
const card = (over: Partial<Card> = {}): Card => ({
  id: "a",
  status: "COLLECTING",
  status_changed_at: ago(10),
  assignee_id: "val-1",
  reviewer_id: "qa-1",
  needs_reassignment: false,
  department_codes: ["VALIDATION"],
  ...over,
});

describe("경과 시간 — 1시간 넘으면 주황색 (2026-11-09)", () => {
  it("분 단위로 세고 형식을 맞춤", () => {
    expect(elapsedMinutes(ago(72), NOW)).toBe(72);
    expect(elapsedMinutes(undefined, NOW)).toBeNull();
    expect(elapsedMinutes("not-a-date", NOW)).toBeNull();
    expect([0, 18, 60, 72].map(formatElapsed)).toEqual(["방금", "18분째", "1시간째", "1시간 12분째"]);
  });

  it("사람이 움직여야 하는 상태에서 60분을 넘을 때만", () => {
    expect(isOverdue(card({ status_changed_at: ago(60) }), NOW)).toBe(false); // 딱 1시간은 아직
    expect(isOverdue(card({ status_changed_at: ago(61) }), NOW)).toBe(true);
    const watched: ActionItemStatus[] = ["ASSIGNED", "COLLECTING", "QA_REVIEW"];
    const notWatched: ActionItemStatus[] = ["DRAFT", "CONFIRMED", "SUBMITTED", "AUDIT_READY"];
    for (const status of watched) expect(isOverdue(card({ status, status_changed_at: ago(90) }), NOW)).toBe(true);
    for (const status of notWatched) expect(isOverdue(card({ status, status_changed_at: ago(90) }), NOW)).toBe(false);
  });
});

describe("내 담당 — 지금 고른 역할 기준", () => {
  it("담당자: 내가 담당인 건", () => {
    expect(isMine(card(), me("val-1", "ASSIGNEE"))).toBe(true);
    expect(isMine(card(), me("val-2", "ASSIGNEE"))).toBe(false);
  });

  it("책임자: 내가 책임자이고 검토 대기인 건", () => {
    expect(isMine(card({ status: "QA_REVIEW" }), me("qa-1", "REVIEWER"))).toBe(true);
    expect(isMine(card({ status: "COLLECTING" }), me("qa-1", "REVIEWER"))).toBe(false);
  });

  it("Back Room Lead: 재배정이 필요한 건, 그 밖의 역할은 없음", () => {
    expect(isMine(card({ needs_reassignment: true }), me("lead-1", "BACK_ROOM_LEAD"))).toBe(true);
    expect(isMine(card(), me("lead-1", "BACK_ROOM_LEAD"))).toBe(false);
    expect(isMine(card(), me("val-1", "SCRIBE"))).toBe(false);
  });

  it("내 담당 → 그 밖 → 배정 전 순서, 같은 묶음은 원래 순서", () => {
    const items = [
      card({ id: "draft", status: "DRAFT", assignee_id: null }),
      card({ id: "other1", assignee_id: "val-2" }),
      card({ id: "mine1" }),
      card({ id: "other2", assignee_id: "qa-2" }),
      card({ id: "mine2", status: "ASSIGNED" }),
    ];
    expect(sortForActor(items, me("val-1", "ASSIGNEE")).map((i) => i.id)).toEqual(["mine1", "mine2", "other1", "other2", "draft"]);
  });
});

describe("담당자 변경 버튼 — contracts §3.1 P5", () => {
  it("담당자 본인, ASSIGNED·COLLECTING에서만", () => {
    expect(reassignMode(card({ status: "ASSIGNED" }), me("val-1", "ASSIGNEE"))).toBe("SELF");
    expect(reassignMode(card({ status: "COLLECTING" }), me("val-1", "ASSIGNEE"))).toBe("SELF");
    expect(reassignMode(card({ status: "SUBMITTED" }), me("val-1", "ASSIGNEE"))).toBeNull();
    expect(reassignMode(card(), me("val-2", "ASSIGNEE"))).toBeNull(); // 남의 건
  });

  it("Back Room Lead는 재배정이 필요할 때만, 다른 역할은 없음", () => {
    expect(reassignMode(card({ needs_reassignment: true }), me("lead-1", "BACK_ROOM_LEAD"))).toBe("LEAD");
    expect(reassignMode(card(), me("lead-1", "BACK_ROOM_LEAD"))).toBeNull();
    expect(reassignMode(card({ needs_reassignment: true }), me("qa-1", "REVIEWER"))).toBeNull();
    expect(reassignMode(card({ needs_reassignment: true }), me("head-1", "QA"))).toBeNull();
  });

  it("선택지는 같은 부서 · 활성 · ASSIGNEE 역할 · 지금 담당자 제외", () => {
    const people = MOCK_PEOPLE_REGISTRY.map((p) => (p.person_id === "prd-1" ? { ...p, active: false } : p));
    expect(reassignCandidates(people, card()).map((p) => p.person_id)).toEqual(["val-2"]);
    expect(reassignCandidates(people, card({ department_codes: ["QA"], assignee_id: "qa-2" }))).toEqual([]);
    expect(reassignCandidates(people, card({ department_codes: ["PRODUCTION"], assignee_id: "prd-1" }))).toEqual([]); // 비활성 제외
  });

  it("ID를 이름으로 (모르면 ID 그대로)", () => {
    expect(personName(MOCK_PEOPLE_REGISTRY, "val-2")).toBe("정하은");
    expect(personName(MOCK_PEOPLE_REGISTRY, "ghost-9")).toBe("ghost-9");
    expect(personName(MOCK_PEOPLE_REGISTRY, null)).toBeNull();
  });
});
