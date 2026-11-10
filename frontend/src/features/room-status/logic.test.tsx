import { describe, expect, it } from "vitest";
import type { ActionItem, Auditor } from "@/shared/contracts";
import { MOCK_PEOPLE_REGISTRY } from "@/mocks/people.mock";
import { buildScene, type ScheduleSlotLite } from "@/features/office-floor/scene";
import { byZone } from "./logic";

const NOW = Date.parse("2026-11-10T02:20:00Z");
const at = (m: number) => new Date(NOW + m * 60_000).toISOString();
const AUD: Auditor[] = [{ auditor_id: "aud-a", audit_session_id: "s", code: "A", name: "감사관 A" }];
const item = (id: string, assignee_id: string, status: ActionItem["status"]): ActionItem =>
  ({ id, display_no: id, title: id, status, assignee_id, reviewer_id: "qa-1", department_codes: ["VALIDATION"], evidence_type_codes: [] }) as Partial<ActionItem> as ActionItem;
const slot = (action_item_id: string, start: number): ScheduleSlotLite => ({
  id: `s-${action_item_id}`, auditor_id: "aud-a", kind: "ACTION_ITEM", action_item_id, starts_at: at(start), ends_at: at(start + 10), status: "CONFIRMED",
});

describe("하단 한 줄 현황 = 사무실 애니메이션과 같은 위치·문구", () => {
  const items = [item("A-01", "val-1", "AUDIT_READY"), item("A-02", "val-2", "AUDIT_READY"), item("B-01", "prd-1", "COLLECTING")];
  const zones = byZone(buildScene({ items, slots: [slot("A-01", -3), slot("A-02", 7)], people: MOCK_PEOPLE_REGISTRY, auditors: AUD }, NOW));
  const names = (z: keyof typeof zones) => zones[z].map((a) => a.name);

  it("일정 진행 중 → Front Room, 10분 이내 → 복도(T-n), 나머지 → Back Room", () => {
    expect(names("FRONT")).toEqual(["김도윤"]);
    expect(zones.FRONT[0].activity).toBe("A-01 제시 중");
    expect(names("HALL")).toEqual(["정하은"]);
    expect(zones.HALL[0].activity).toBe("A-02 입장 대기 T-7");
    expect(zones.BACK.find((a) => a.name === "한지호")?.activity).toBe("B-01 수집 중");
  });

  it("감사관은 넣지 않음 (우리 쪽 담당자·책임자만)", () => {
    expect(Object.values(zones).flat().every((a) => a.kind === "STAFF")).toBe(true);
  });
});
