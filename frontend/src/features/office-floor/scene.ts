// Command Center 하단 사무실 애니메이션 — 데이터 → 장면 규칙 (담당: 유수환, 2026-11-09 결정)
// 화면(OfficeFloor.tsx)은 이 결과를 그리기만 합니다. 규칙은 docs/command-center.md "사무실 현황".
import type { ActionItem, ActionItemStatus, Auditor, Person } from "@/shared/contracts";

/** 일정 칸 (contracts §3.4, GET /api/v1/schedule-slots) — 이 화면에서 쓰는 칸만 */
export interface ScheduleSlotLite {
  id: string;
  auditor_id: string;
  kind: "ACTION_ITEM" | "FIXED" | "BREAK" | string;
  action_item_id: string | null;
  starts_at: string;
  ends_at: string;
  status: "CONFIRMED" | "CANCELLED" | string;
}

export type Zone = "BACK" | "HALL" | "FRONT";
/** 몸 색 (PPT 기준): 일하는 중 초록 · 대기 연초록 · 책임자 남색 · 이동·제시 주황 · 감사관 */
export type Look = "WORKING" | "WAITING" | "REVIEWER" | "MOVING" | "AUDITOR";

export interface FloorActor {
  id: string;
  name: string;
  kind: "STAFF" | "AUDITOR";
  zone: Zone;
  look: Look;
  /** 서류 상자 들고 있음 (수집 중) */
  carrying: boolean;
  /** 말풍선 두 번째 줄 */
  activity: string;
  /** Front Room에서 마주 앉을 감사관 (제시 중일 때) */
  withAuditor: string | null;
}

/** 일정 시작 몇 분 전에 복도로 나가 대기하나 (스케줄러 T-10 알림과 같은 시점) */
export const HALL_LEAD_MINUTES = 10;

const MIN = 60_000;
const ACTIVE: ActionItemStatus[] = ["COLLECTING", "ASSIGNED", "SUBMITTED", "QA_REVIEW", "AUDIT_READY"];
const ACTIVITY: Partial<Record<ActionItemStatus, string>> = {
  COLLECTING: "수집 중",
  ASSIGNED: "배정됨",
  SUBMITTED: "검증 중",
  QA_REVIEW: "검토 대기",
  AUDIT_READY: "감사 대기",
};
const label = (i: Pick<ActionItem, "display_no" | "title">) => i.display_no ?? i.title;

/** 담당자로 보일 사람: ASSIGNEE 역할. 그 외 REVIEWER 역할은 책임자 */
const isAssigneePerson = (p: Person) => p.roles.includes("ASSIGNEE");
const isReviewerPerson = (p: Person) => !isAssigneePerson(p) && p.roles.includes("REVIEWER");

/** 화면에 책상을 둘 사람: 활성이면서 담당자·책임자 역할이 있는 사람 (이름순, 담당자 먼저) */
export function staffOf(people: readonly Person[]): Person[] {
  return people
    .filter((p) => p.active && (isAssigneePerson(p) || isReviewerPerson(p)))
    .sort((a, b) => Number(isReviewerPerson(a)) - Number(isReviewerPerson(b)) || a.name.localeCompare(b.name, "ko"));
}

interface SlotWindow {
  slot: ScheduleSlotLite;
  item: ActionItem;
  start: number;
  end: number;
}

function itemSlots(slots: readonly ScheduleSlotLite[], items: readonly ActionItem[]): SlotWindow[] {
  const byId = new Map(items.map((i) => [i.id, i]));
  return slots
    .filter((s) => s.status === "CONFIRMED" && s.kind === "ACTION_ITEM" && s.action_item_id && byId.has(s.action_item_id))
    .map((s) => ({ slot: s, item: byId.get(s.action_item_id!)!, start: Date.parse(s.starts_at), end: Date.parse(s.ends_at) }))
    .sort((a, b) => a.start - b.start);
}

function staffActor(p: Person, items: readonly ActionItem[], windows: readonly SlotWindow[], now: number): FloorActor {
  const base = { id: p.person_id, name: p.name, kind: "STAFF" as const, withAuditor: null, carrying: false };
  if (isAssigneePerson(p)) {
    const mine = windows.filter((w) => w.item.assignee_id === p.person_id);
    // 진행 중인 리뷰 → Front Room에서 제시
    const live = mine.find((w) => now >= w.start && now < w.end);
    if (live) return { ...base, zone: "FRONT", look: "MOVING", activity: `${label(live.item)} 제시 중`, withAuditor: live.slot.auditor_id };
    // 10분 이내 시작 → 복도에서 대기 (T-n)
    const soon = mine.find((w) => now < w.start && w.start - now <= HALL_LEAD_MINUTES * MIN);
    if (soon) {
      const t = Math.ceil((soon.start - now) / MIN);
      return { ...base, zone: "HALL", look: "MOVING", carrying: true, activity: `${label(soon.item)} 입장 대기 T-${t}` };
    }
    // Back Room: 가장 급한 1건 + 외 n건
    const own = items.filter((i) => i.assignee_id === p.person_id && ACTIVE.includes(i.status));
    own.sort((a, b) => ACTIVE.indexOf(a.status) - ACTIVE.indexOf(b.status) || (a.display_no ?? "").localeCompare(b.display_no ?? "", "en", { numeric: true }));
    const top = own[0];
    if (!top) return { ...base, zone: "BACK", look: "WAITING", activity: "대기" };
    const more = own.length > 1 ? ` 외 ${own.length - 1}건` : "";
    const working = top.status === "COLLECTING" || top.status === "ASSIGNED";
    return { ...base, zone: "BACK", look: working ? "WORKING" : "WAITING", carrying: top.status === "COLLECTING", activity: `${label(top)} ${ACTIVITY[top.status]}${more}` };
  }
  // 책임자: 검토 대기 건이 있으면 검토 중
  const review = items.filter((i) => i.reviewer_id === p.person_id && i.status === "QA_REVIEW");
  const activity = review.length ? `${label(review[0])} 검토 중${review.length > 1 ? ` 외 ${review.length - 1}건` : ""}` : "대기";
  return { ...base, zone: "BACK", look: "REVIEWER", activity };
}

function auditorActor(a: Auditor, windows: readonly SlotWindow[], now: number, timeZone?: string): FloorActor {
  const mine = windows.filter((w) => w.slot.auditor_id === a.auditor_id);
  const live = mine.find((w) => now >= w.start && now < w.end);
  const next = mine.find((w) => w.start > now);
  const hhmm = (ms: number) => new Date(ms).toLocaleTimeString("ko-KR", { hour: "2-digit", minute: "2-digit", hour12: false, timeZone });
  const activity = live ? `${label(live.item)} 리뷰 중` : next ? `다음 ${label(next.item)} ${hhmm(next.start)}` : "대기";
  return { id: `auditor:${a.auditor_id}`, name: a.name, kind: "AUDITOR", zone: "FRONT", look: "AUDITOR", carrying: false, activity, withAuditor: a.auditor_id };
}

/** 지금(now) 이 사무실의 모습. 같은 입력이면 같은 결과 (테스트 가능) */
export function buildScene(
  input: { items: readonly ActionItem[]; slots: readonly ScheduleSlotLite[]; people: readonly Person[]; auditors: readonly Auditor[] },
  now: number,
  timeZone?: string,
): FloorActor[] {
  const windows = itemSlots(input.slots, input.items);
  const staff = staffOf(input.people).map((p) => staffActor(p, input.items, windows, now));
  const auditors = [...input.auditors].sort((a, b) => a.code.localeCompare(b.code)).map((a) => auditorActor(a, windows, now, timeZone));
  return [...staff, ...auditors];
}
