import { describe, expect, it } from "vitest";
import type { ActionItem, Auditor } from "@/shared/contracts";
import { MOCK_PEOPLE_REGISTRY } from "@/mocks/people.mock";
import { HALL_LEAD_MINUTES, buildScene, staffOf, type ScheduleSlotLite } from "./scene";
import { computeLayout, walkPath } from "./layout";

const NOW = Date.parse("2026-11-09T02:20:00Z"); // 11:20 KST
const min = (m: number) => new Date(NOW + m * 60_000).toISOString();
const AUD: Auditor[] = [
  { auditor_id: "aud-b", audit_session_id: "s", code: "B", name: "감사관 B" },
  { auditor_id: "aud-a", audit_session_id: "s", code: "A", name: "감사관 A" },
];
const item = (id: string, over: Partial<ActionItem>): ActionItem =>
  ({ id, display_no: id, title: id, status: "COLLECTING", assignee_id: "val-1", reviewer_id: "qa-1", department_codes: ["VALIDATION"], evidence_type_codes: [], ...over }) as ActionItem;
const slot = (id: string, action_item_id: string | null, start: number, end: number, over: Partial<ScheduleSlotLite> = {}): ScheduleSlotLite => ({
  id, auditor_id: "aud-a", kind: "ACTION_ITEM", action_item_id, starts_at: min(start), ends_at: min(end), status: "CONFIRMED", ...over,
});

const scene = (items: ActionItem[], slots: ScheduleSlotLite[], now = NOW) =>
  new Map(buildScene({ items, slots, people: MOCK_PEOPLE_REGISTRY, auditors: AUD }, now, "Asia/Seoul").map((a) => [a.id, a]));

describe("누가 책상을 받나", () => {
  it("활성 담당자·책임자만, 담당자 먼저 이름순 (Back Room Lead·Scribe 제외)", () => {
    const ids = staffOf(MOCK_PEOPLE_REGISTRY).map((p) => p.person_id);
    expect(ids.slice(0, 4).sort()).toEqual(["prd-1", "qa-2", "val-1", "val-2"]);
    expect(ids.slice(4).sort()).toEqual(["head-1", "prd-2", "qa-1"]);
    expect(ids).not.toContain("lead-1");
    expect(ids).not.toContain("scribe-1");
    const inactive = MOCK_PEOPLE_REGISTRY.map((p) => (p.person_id === "val-2" ? { ...p, active: false } : p));
    expect(staffOf(inactive).map((p) => p.person_id)).not.toContain("val-2");
  });
});

describe("담당자 위치 — 일정 10분 전 복도, 시작하면 Front Room", () => {
  const items = [item("A-01", { status: "COLLECTING" }), item("A-02", { status: "ASSIGNED" })];

  it("일정이 멀면 Back Room에서 가장 급한 건 + 외 n건 (수집 중이면 서류 상자)", () => {
    const kim = scene(items, [slot("s1", "A-01", 30, 40)]).get("val-1")!;
    expect(kim).toMatchObject({ zone: "BACK", look: "WORKING", carrying: true, activity: "A-01 수집 중 외 1건" });
  });

  it(`${HALL_LEAD_MINUTES}분 이내면 복도에서 T-카운트다운`, () => {
    expect(scene(items, [slot("s1", "A-01", 10, 20)]).get("val-1")).toMatchObject({ zone: "HALL", look: "MOVING", activity: "A-01 입장 대기 T-10" });
    expect(scene(items, [slot("s1", "A-01", 9, 19)]).get("val-1")!.activity).toBe("A-01 입장 대기 T-9");
    expect(scene(items, [slot("s1", "A-01", 11, 21)]).get("val-1")!.zone).toBe("BACK");
  });

  it("시작~끝 사이는 Front Room에서 제시, 감사관은 리뷰 중", () => {
    const s = scene(items, [slot("s1", "A-01", -2, 8)]);
    expect(s.get("val-1")).toMatchObject({ zone: "FRONT", look: "MOVING", activity: "A-01 제시 중", withAuditor: "aud-a" });
    expect(s.get("auditor:aud-a")).toMatchObject({ zone: "FRONT", look: "AUDITOR", activity: "A-01 리뷰 중" });
  });

  it("끝나면 다시 Back Room", () => {
    expect(scene(items, [slot("s1", "A-01", -12, -2)]).get("val-1")!.zone).toBe("BACK");
  });

  it("취소된 칸 · 고정 일정 · 다른 세션 건은 무시", () => {
    const s = scene(items, [slot("c", "A-01", -1, 9, { status: "CANCELLED" }), slot("f", null, -1, 9, { kind: "FIXED" }), slot("x", "Z-99", -1, 9)]);
    expect(s.get("val-1")!.zone).toBe("BACK");
    expect(s.get("auditor:aud-a")!.activity).toBe("대기");
  });
});

describe("대기 · 책임자 · 감사관", () => {
  it("할 일이 제출 이후뿐이면 대기 색, 없으면 '대기'", () => {
    const s = scene([item("A-01", { status: "QA_REVIEW" })], []);
    expect(s.get("val-1")).toMatchObject({ look: "WAITING", carrying: false, activity: "A-01 검토 대기" });
    expect(s.get("val-2")).toMatchObject({ zone: "BACK", look: "WAITING", activity: "대기" });
  });

  it("책임자는 검토 대기 건이 있으면 '검토 중'", () => {
    const s = scene([item("A-01", { status: "QA_REVIEW" }), item("A-02", { status: "QA_REVIEW" })], []);
    expect(s.get("qa-1")).toMatchObject({ look: "REVIEWER", zone: "BACK", activity: "A-01 검토 중 외 1건" });
    expect(s.get("prd-2")!.activity).toBe("대기");
  });

  it("감사관은 코드 순, 다음 일정 시각을 보여 줌", () => {
    const list = buildScene({ items: [item("A-01", {})], slots: [slot("s1", "A-01", 25, 35)], people: [], auditors: AUD }, NOW, "Asia/Seoul");
    expect(list.map((a) => a.name)).toEqual(["감사관 A", "감사관 B"]);
    expect(list[0].activity).toBe("다음 A-01 11:45");
  });
});

describe("배치와 걷는 길", () => {
  const layout = computeLayout(1000, ["a", "b", "c", "d", "e"], ["aud-a", "aud-b"]);

  it("책상은 Back Room 안에 줄을 맞춰 놓이고, 너비가 좁으면 줄이 늘어남", () => {
    for (const p of layout.desks.values()) {
      expect(p.x).toBeGreaterThan(layout.back.left);
      expect(p.x).toBeLessThan(layout.back.right);
    }
    const narrow = computeLayout(360, ["a", "b", "c", "d", "e"], ["aud-a"]);
    expect(new Set([...narrow.desks.values()].map((p) => p.y)).size).toBeGreaterThan(new Set([...layout.desks.values()].map((p) => p.y)).size);
    expect(layout.frontSeats.get("aud-b")!.auditor.y).toBeGreaterThan(layout.frontSeats.get("aud-a")!.auditor.y);
  });

  it("책상에서 Front Room까지: 옆으로 비켜 → 큰 통로 → 가로 → 자리", () => {
    const from = layout.desks.get("a")!;
    const to = layout.frontSeats.get("aud-a")!.presenter;
    const path = walkPath(from, to, layout);
    expect(path[0].y).toBe(from.y); // 먼저 옆으로
    expect(path.some((p) => p.y === layout.aisleY)).toBe(true); // 통로를 지남
    expect(path[path.length - 1]).toEqual(to);
    expect(walkPath(to, to, layout)).toEqual([]);
  });
});
