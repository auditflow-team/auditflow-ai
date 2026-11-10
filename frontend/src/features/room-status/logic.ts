// 하단 한 줄 현황 규칙 (담당: 유수환). 위치·문구는 Command Center 사무실 애니메이션과 같은 scene.ts 결과를 씁니다.
// 그래서 애니메이션과 한 줄 현황이 서로 다른 말을 하지 않습니다 (규칙: docs/command-center.md ④).
import type { FloorActor, Zone } from "@/features/office-floor/scene";

export const ZONES: Zone[] = ["BACK", "HALL", "FRONT"];

/** 우리 쪽 사람(담당자·책임자)만 구역별로. 감사관은 늘 Front Room이라 빼고, 일정 있는 사람이 먼저 보이게 그대로 둠 */
export function byZone(actors: readonly FloorActor[]): Record<Zone, FloorActor[]> {
  const out: Record<Zone, FloorActor[]> = { BACK: [], HALL: [], FRONT: [] };
  for (const a of actors) if (a.kind === "STAFF") out[a.zone].push(a);
  return out;
}
