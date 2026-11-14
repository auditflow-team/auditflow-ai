// Ready & Schedule 화면 규칙 (담당: 유수환). 화면과 분리해 테스트합니다.
// 시각은 서버가 UTC로 주고, 화면은 한국 시간(KST, UTC+9, 서머타임 없음)으로 그립니다.
import type { ActionItem, Auditor } from "@/shared/contracts";

/** contracts §3.4 일정 칸 */
export interface ScheduleSlot {
  id: string;
  audit_session_id: string;
  auditor_id: string;
  kind: "ACTION_ITEM" | "FIXED" | "BREAK";
  action_item_id: string | null;
  label: string;
  starts_at: string; // UTC ISO 8601
  ends_at: string;
  status: "CONFIRMED" | "CANCELLED";
  cancel_reason: string | null;
}

const KST_MS = 9 * 60 * 60_000;

/** KST 날짜 "YYYY-MM-DD" */
export const kstDay = (iso: string) => new Date(Date.parse(iso) + KST_MS).toISOString().slice(0, 10);

/** KST 하루 안의 분 (09:30 → 570) */
export const kstMinutes = (iso: string) => {
  const d = new Date(Date.parse(iso) + KST_MS);
  return d.getUTCHours() * 60 + d.getUTCMinutes();
};

/** KST 날짜 + "HH:MM" → UTC ISO */
export function kstToIso(day: string, hhmm: string): string {
  const [h, m] = hhmm.split(":").map(Number);
  const [y, mo, d] = day.split("-").map(Number);
  return new Date(Date.UTC(y, mo - 1, d, h, m) - KST_MS).toISOString();
}

export const hhmm = (min: number) => `${String(Math.floor(min / 60)).padStart(2, "0")}:${String(min % 60).padStart(2, "0")}`;

/** 탭에 쓸 날짜 — 확정 일정이 있는 날 + 오늘, 오름차순 */
export function scheduleDays(slots: readonly ScheduleSlot[], nowIso: string): string[] {
  const days = new Set(slots.filter((s) => s.status === "CONFIRMED").map((s) => kstDay(s.starts_at)));
  days.add(kstDay(nowIso));
  return [...days].sort();
}

/** 탭 수 (2026-11-12: 요일 대신 DAY1~DAY5) */
export const DAY_TAB_COUNT = 5;

/**
 * DAY 탭 — 일정이 있는 날 + 오늘을 순서대로 DAY1, DAY2 … 로 붙이고, 5개가 안 되면 마지막 날 다음 날짜로 채웁니다.
 * (감사 날짜가 이어지지 않아도 '몇 번째 감사일'로 보이게. 날짜는 탭에 마우스를 올리면 보임)
 */
export function dayTabs(slots: readonly ScheduleSlot[], nowIso: string): { day: string; no: number }[] {
  const days = scheduleDays(slots, nowIso);
  while (days.length < DAY_TAB_COUNT) {
    const [y, m, d] = days[days.length - 1].split("-").map(Number);
    days.push(new Date(Date.UTC(y, m - 1, d + 1)).toISOString().slice(0, 10));
  }
  return days.map((day, i) => ({ day, no: i + 1 }));
}

/** 휴식(BREAK)은 화면에 그리지 않음 (2026-11-12). 겹침은 서버가 그대로 막습니다 */
export const visibleSlots = (slots: readonly ScheduleSlot[]) => slots.filter((s) => s.kind !== "BREAK");

/** "11/05 (목)" */
export function dayLabel(day: string): string {
  const [y, m, d] = day.split("-").map(Number);
  const w = "일월화수목금토"[new Date(Date.UTC(y, m - 1, d)).getUTCDay()];
  return `${m}/${String(d).padStart(2, "0")} (${w})`;
}

/** 그 날의 확정 칸 (취소 칸은 그리지 않음 — 기록은 Audit Trail에 남음) */
export const slotsOnDay = (slots: readonly ScheduleSlot[], day: string) =>
  slots.filter((s) => s.status === "CONFIRMED" && kstDay(s.starts_at) === day);

/** 세로 범위: 기본 06:00–21:00 (2026-11-12), 칸이 밖에 있으면 30분 단위로 넓힘 */
export function gridRange(slots: readonly ScheduleSlot[]): { start: number; end: number } {
  let start = 6 * 60;
  let end = 21 * 60;
  for (const s of slots) {
    start = Math.min(start, Math.floor(kstMinutes(s.starts_at) / 30) * 30);
    end = Math.max(end, Math.ceil((kstMinutes(s.starts_at) + slotMinutes(s)) / 30) * 30);
  }
  return { start, end: Math.min(end, 24 * 60) };
}

export const slotMinutes = (s: Pick<ScheduleSlot, "starts_at" | "ends_at">) => Math.round((Date.parse(s.ends_at) - Date.parse(s.starts_at)) / 60_000);

/** 배치할 수 있는 건 = 감사 대기(AUDIT_READY)이고 QA 승인됨(2026-11-13 ADR-018, 서버도 409 QA_NOT_APPROVED)이면서 확정 일정이 아직 없는 건, 번호순.
 *  qa_approved가 없는 값(MOCK 전용 후보)은 승인된 것으로 봅니다 — 실제 API는 항상 보냄 */
export function readyToPlace(items: readonly ActionItem[], slots: readonly ScheduleSlot[]): ActionItem[] {
  const placed = new Set(slots.filter((s) => s.status === "CONFIRMED" && s.action_item_id).map((s) => s.action_item_id));
  return items
    .filter((i) => i.status === "AUDIT_READY" && i.qa_approved !== false && !placed.has(i.id))
    .sort((a, b) => (a.display_no ?? "￿").localeCompare(b.display_no ?? "￿", "en", { numeric: true }));
}

/** 기본 감사관 = 그 건을 요청한 감사관 (번호 앞글자 A-01 → A). 모르면 첫 감사관 */
export function defaultAuditorId(item: Pick<ActionItem, "display_no"> | undefined, auditors: readonly Auditor[]): string | null {
  const code = /^([A-Z])-\d+/.exec(item?.display_no ?? "")?.[1];
  return auditors.find((a) => a.code === code)?.auditor_id ?? auditors[0]?.auditor_id ?? null;
}

/** 같은 감사관의 확정 칸과 겹치는 칸 (서버가 409로 다시 막음 — 화면은 미리 알려 주기만) */
export function findOverlap(slots: readonly ScheduleSlot[], auditor_id: string, starts_at: string, ends_at: string): ScheduleSlot | null {
  const s = Date.parse(starts_at);
  const e = Date.parse(ends_at);
  return slots.find((x) => x.status === "CONFIRMED" && x.auditor_id === auditor_id && Date.parse(x.starts_at) < e && s < Date.parse(x.ends_at)) ?? null;
}
