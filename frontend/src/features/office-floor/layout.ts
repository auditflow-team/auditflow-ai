// 사무실 배치 계산 (담당: 유수환). 너비와 인원수만 받아 자리·통로 좌표를 돌려줍니다. 화면과 분리해 테스트합니다.

export interface Point {
  x: number;
  y: number;
}

export interface FloorLayout {
  width: number;
  height: number;
  /** 구역 경계 (x, px) */
  back: { left: number; right: number };
  hall: { left: number; right: number };
  front: { left: number; right: number };
  /** 사람 id → 책상 자리 (발끝 기준) */
  desks: Map<string, Point>;
  /** 걷는 큰 통로 (Back Room 아래쪽 가로줄) */
  aisleY: number;
  /** 복도 대기 자리 (순서대로) */
  hallSpots: Point[];
  /** 감사관 id → 감사관 자리 / 제시하는 사람 자리 / 테이블 */
  frontSeats: Map<string, { auditor: Point; presenter: Point; table: Point }>;
}

export const DESK_SPACING = 120;
export const ROW_SPACING = 96;
const TOP = 112; // 첫 줄 발끝 y (팻말·말풍선 자리)
const BOTTOM_PAD = 56;

/** 화면 너비에 맞춰 책상을 줄 세움. 너비가 좁으면 열이 줄고 줄이 늘어남 */
export function computeLayout(width: number, staffIds: readonly string[], auditorIds: readonly string[]): FloorLayout {
  const w = Math.max(width, 320);
  const back = { left: w * 0.02, right: w * 0.5 };
  const hall = { left: w * 0.53, right: w * 0.675 };
  const front = { left: w * 0.7, right: w * 0.98 };

  const cols = Math.max(1, Math.floor((back.right - back.left) / DESK_SPACING));
  const rows = Math.max(1, Math.ceil(staffIds.length / cols));
  const colW = (back.right - back.left) / cols;
  const desks = new Map<string, Point>();
  staffIds.forEach((id, i) => {
    const r = Math.floor(i / cols);
    const c = i % cols;
    desks.set(id, { x: back.left + colW * (c + 0.5), y: TOP + r * ROW_SPACING });
  });
  const lastRowY = TOP + (rows - 1) * ROW_SPACING;
  const aisleY = lastRowY + 48;

  const hallX = (hall.left + hall.right) / 2;
  const hallSpots = Array.from({ length: 6 }, (_, i) => ({ x: hallX, y: aisleY - i * 72 }));

  const frontSeats = new Map<string, { auditor: Point; presenter: Point; table: Point }>();
  const fw = front.right - front.left;
  auditorIds.forEach((id, i) => {
    const y = TOP + 24 + i * 112;
    frontSeats.set(id, {
      table: { x: front.left + fw * 0.5, y: y + 6 },
      presenter: { x: front.left + fw * 0.2, y },
      auditor: { x: front.left + fw * 0.8, y },
    });
  });
  const frontBottom = TOP + 24 + Math.max(0, auditorIds.length - 1) * 112 + 40;

  return { width: w, height: Math.max(aisleY, frontBottom) + BOTTOM_PAD, back, hall, front, desks, aisleY, hallSpots, frontSeats };
}

/**
 * from → to 걷는 길. 책상을 밟지 않도록: 책상 옆 빈칸으로 비켜 → 큰 통로로 내려와 → 가로로 걸어 → 목적지로 올라감.
 * 같은 구역 안 짧은 이동도 같은 방식.
 */
export function walkPath(from: Point, to: Point, layout: FloorLayout): Point[] {
  if (Math.hypot(from.x - to.x, from.y - to.y) < 1) return [];
  const pts: Point[] = [];
  const side = (p: Point): Point => {
    const inBack = p.x <= layout.back.right && p.y < layout.aisleY - 1;
    return inBack ? { x: p.x + DESK_SPACING / 2 - 6, y: p.y } : p;
  };
  const a = side(from);
  const b = side(to);
  if (a !== from) pts.push(a);
  if (Math.abs(a.y - layout.aisleY) > 1) pts.push({ x: a.x, y: layout.aisleY });
  if (Math.abs(a.x - b.x) > 1) pts.push({ x: b.x, y: layout.aisleY });
  if (Math.abs(b.y - layout.aisleY) > 1) pts.push(b);
  if (b !== to) pts.push(to);
  return pts;
}
