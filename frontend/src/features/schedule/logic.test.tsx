import { describe, expect, it } from "vitest";
import type { ActionItem, Auditor } from "@/shared/contracts";
import { MOCK_AUDITORS, MOCK_SCHEDULE } from "@/mocks";
import {
  dayLabel,
  dayTabs,
  defaultAuditorId,
  findOverlap,
  gridRange,
  kstDay,
  kstMinutes,
  kstToIso,
  readyToPlace,
  scheduleDays,
  slotsOnDay,
  visibleSlots,
  type ScheduleSlot,
} from "./logic";

const A = "aud-a";
const B = "aud-b";
const auditors: Auditor[] = [
  { auditor_id: A, code: "A", name: "감사관 A", audit_session_id: "s" },
  { auditor_id: B, code: "B", name: "감사관 B", audit_session_id: "s" },
];

const slot = (id: string, day: string, start: string, minutes: number, over: Partial<ScheduleSlot> = {}): ScheduleSlot => {
  const starts_at = kstToIso(day, start);
  return {
    id,
    audit_session_id: "s",
    auditor_id: A,
    kind: "FIXED",
    action_item_id: null,
    label: id,
    starts_at,
    ends_at: new Date(Date.parse(starts_at) + minutes * 60_000).toISOString(),
    status: "CONFIRMED",
    cancel_reason: null,
    ...over,
  };
};

const item = (id: string, display_no: string | null, status: ActionItem["status"] = "AUDIT_READY") => ({ id, display_no, status, title: id }) as ActionItem;

describe("한국 시간(KST)으로 그림 — 서버는 UTC", () => {
  it("KST 날짜·분 ↔ UTC", () => {
    expect(kstToIso("2026-11-05", "10:30")).toBe("2026-11-05T01:30:00.000Z");
    expect(kstDay("2026-11-04T15:30:00Z")).toBe("2026-11-05"); // UTC 전날 밤 = KST 다음 날 00:30
    expect(kstMinutes("2026-11-04T15:30:00Z")).toBe(30);
    expect(dayLabel("2026-11-05")).toBe("11/05 (목)");
  });

  it("날짜 탭 = 확정 일정이 있는 날 + 오늘 (취소만 있는 날은 빼고)", () => {
    const slots = [slot("x", "2026-11-05", "10:30", 30), slot("y", "2026-11-06", "11:00", 30, { status: "CANCELLED" })];
    expect(scheduleDays(slots, "2026-11-10T02:00:00Z")).toEqual(["2026-11-05", "2026-11-10"]);
    expect(slotsOnDay(slots, "2026-11-06")).toEqual([]);
  });

  it("세로 범위 기본 06:00–21:00, 밖의 칸이 있으면 30분 단위로 넓힘 (2026-11-12)", () => {
    expect(gridRange([])).toEqual({ start: 360, end: 1260 });
    expect(gridRange([slot("x", "2026-11-05", "05:10", 30), slot("y", "2026-11-05", "21:00", 20)])).toEqual({ start: 300, end: 1290 });
  });

  it("DAY 탭: 일정 있는 날 + 오늘을 DAY1·DAY2…, 5개가 안 되면 다음 날로 채움 / 휴식은 그리지 않음 (2026-11-12)", () => {
    const slots = [slot("x", "2026-11-05", "10:30", 30), slot("b", "2026-11-05", "12:00", 60, { kind: "BREAK" })];
    expect(dayTabs(slots, "2026-11-12T02:00:00Z")).toEqual([
      { day: "2026-11-05", no: 1 }, { day: "2026-11-12", no: 2 }, { day: "2026-11-13", no: 3 },
      { day: "2026-11-14", no: 4 }, { day: "2026-11-15", no: 5 },
    ]);
    expect(dayTabs([], "2026-11-30T02:00:00Z").map((t) => t.day)).toEqual(["2026-11-30", "2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04"]);
    expect(visibleSlots(slots).map((s) => s.id)).toEqual(["x"]);
  });
});

describe("배치", () => {
  it("후보 = AUDIT_READY·QA 승인됨이면서 확정 일정이 없는 건, 번호순 (취소된 칸은 다시 후보)", () => {
    const items = [item("i3", "B-01"), item("i1", "A-10"), item("i2", "A-02"), item("i4", "A-03", "QA_REVIEW"), item("i5", "A-04"),
      { ...item("i6", "A-05"), qa_approved: false }]; // QA 검토 중 → 아직 후보 아님 (2026-11-13) // prettier-ignore
    const slots = [
      slot("s1", "2026-11-05", "11:00", 30, { kind: "ACTION_ITEM", action_item_id: "i2" }),
      slot("s2", "2026-11-05", "11:30", 30, { kind: "ACTION_ITEM", action_item_id: "i5", status: "CANCELLED" }),
    ];
    expect(readyToPlace(items, slots).map((i) => i.display_no)).toEqual(["A-04", "A-10", "B-01"]);
  });

  it("기본 감사관 = 요청한 감사관(번호 앞글자), 모르면 첫 감사관", () => {
    expect(defaultAuditorId(item("x", "B-03"), auditors)).toBe(B);
    expect(defaultAuditorId(item("x", null), auditors)).toBe(A);
    expect(defaultAuditorId(undefined, [])).toBeNull();
  });

  it("겹침 안내 — 같은 감사관의 확정 칸만, 끝과 시작이 맞닿는 건 겹침 아님", () => {
    const slots = [slot("lunch", "2026-11-05", "12:00", 60), slot("gone", "2026-11-05", "13:00", 30, { status: "CANCELLED" })];
    const at = (s: string, m: number, who = A) => findOverlap(slots, who, kstToIso("2026-11-05", s), new Date(Date.parse(kstToIso("2026-11-05", s)) + m * 60_000).toISOString());
    expect(at("11:50", 20)?.id).toBe("lunch");
    expect(at("11:30", 30)).toBeNull(); // 12:00에 끝남
    expect(at("13:00", 30)).toBeNull(); // 취소 칸
    expect(at("12:10", 10, B)).toBeNull(); // 다른 감사관
  });
});

describe("MOCK 일정 = 시드(seed_demo_session.py DEMO_FIXED_SLOTS)와 같은 감사관 code", () => {
  it("모든 MOCK 칸의 감사관이 MOCK 감사관 명단에 있음", () => {
    const codes = new Set(MOCK_AUDITORS.map((a) => a.code));
    expect(MOCK_SCHEDULE.every((m) => codes.has(m.auditor_code))).toBe(true);
    expect(MOCK_SCHEDULE.map((m) => `${m.auditor_code} ${m.kind} ${m.start} ${m.minutes}`)).toEqual([
      "A FIXED 10:30 30",
      "B FIXED 10:30 60",
      "A BREAK 12:00 60",
      "B BREAK 12:00 60",
      "B FIXED 13:00 30",
    ]);
  });
});
