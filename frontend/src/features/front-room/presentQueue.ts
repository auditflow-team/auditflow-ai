// 문서 제시 탭의 건 목록 순서 (담당: 유수환, 2026-11-11 결정). 화면 표시만 — 제시 가능 여부는 서버(Release Gate)가 정합니다.
// 제시는 QA 승인된 감사 대기 건만 할 수 있으므로(ADR-020) 그 건만 위에, 확정 일정 시각 순으로. 나머지는 '아직 제시 불가'로 접어 둠.
// qa_approved가 없는 값(예전 MOCK)은 승인된 것으로 봄 — 실제 API는 항상 보냄
import type { ActionItem } from "@/shared/contracts";
import type { ScheduleSlotLite } from "@/features/office-floor/scene";

export interface QueueRow {
  item: ActionItem;
  slot: ScheduleSlotLite | null;
  /** 지금 진행 중이거나 바로 다음 일정 (끝나지 않은 일정 중 가장 이른 것) */
  next: boolean;
}

const no = (i: ActionItem) => i.display_no ?? "￿";
const canPresent = (i: ActionItem) => i.status === "AUDIT_READY" && i.qa_approved !== false;

export function presentQueue(items: readonly ActionItem[], slots: readonly ScheduleSlotLite[], now: number): { ready: QueueRow[]; notReady: ActionItem[] } {
  const slotOf = new Map(
    slots.filter((s) => s.kind === "ACTION_ITEM" && s.status === "CONFIRMED" && s.action_item_id).map((s) => [s.action_item_id as string, s]),
  );
  const ready = items
    .filter(canPresent)
    .map((item) => ({ item, slot: slotOf.get(item.id) ?? null, next: false }))
    .sort((a, b) => {
      if (a.slot && b.slot) return a.slot.starts_at.localeCompare(b.slot.starts_at);
      if (a.slot || b.slot) return a.slot ? -1 : 1; // 일정 있는 건 먼저
      return no(a.item).localeCompare(no(b.item), "en", { numeric: true });
    });
  const upcoming = ready.find((r) => r.slot && Date.parse(r.slot.ends_at) > now);
  if (upcoming) upcoming.next = true;
  const notReady = items.filter((i) => !canPresent(i)).sort((a, b) => no(a).localeCompare(no(b), "en", { numeric: true }));
  return { ready, notReady };
}

/** 문서 제시 탭 필터 (2026-11-11): 감사관(번호 앞글자 A-01 → A) · 담당자 · Action Item 검색(번호·제목) */
export interface PresentFilters {
  auditor: string | null;
  assignee: string | null;
  q: string;
}
export const EMPTY_PRESENT_FILTERS: PresentFilters = { auditor: null, assignee: null, q: "" };

export const auditorOfItem = (i: Pick<ActionItem, "display_no">) => i.display_no?.split("-")[0] ?? null;

export function filterPresent(rows: readonly QueueRow[], f: PresentFilters): QueueRow[] {
  const q = f.q.trim().toLowerCase();
  return rows.filter(
    ({ item }) =>
      (!f.auditor || auditorOfItem(item) === f.auditor) &&
      (!f.assignee || item.assignee_id === f.assignee) &&
      (!q || `${item.display_no ?? ""} ${item.title}`.toLowerCase().includes(q)),
  );
}

/** 내려받을 파일 이름: A-01_VR-0412_v2.0.pdf (파일 이름에 못 쓰는 글자는 _) */
export function downloadName(displayNo: string | null, title: string, version: string): string {
  return `${[displayNo, title, version].filter(Boolean).join("_")}.pdf`.replace(/[\\/:*?"<>|\s]+/g, "_");
}
