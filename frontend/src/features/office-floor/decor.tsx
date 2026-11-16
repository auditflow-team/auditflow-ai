// 사무실 현황 배경 소품 (담당: 유수환, 2026-11-16 그림 개편). 움직이지 않는 그림만 그립니다 — 사람 위치는 scene.ts·layout.ts.
// 외부 그림 파일 없이 div·SVG로 그립니다. 좌표는 각 방(Room) 왼쪽 위 기준입니다.
import type { CSSProperties, ReactNode } from "react";
import { FRAME, WALL_H } from "./layout";

const WALL = "#3F4B6B";
const WALL_EDGE = "#313B55";
const WOOD = "#8B5A2B";

export const FLOOR = {
  /** Back Room: 나무 마루 (가로 판 + 세로 이음매) */
  back: "repeating-linear-gradient(90deg, transparent 0 119px, rgba(150,105,55,.22) 119px 120px), repeating-linear-gradient(0deg, #F1DAB0 0 26px, #E9CFA1 26px 27px)",
  /** 복도: 크림 체크 타일 */
  hall: "repeating-conic-gradient(#EFE6D2 0 25%, #FFFDF8 0 50%) 0 0 / 28px 28px",
  /** Front Room: 파란 카펫 */
  front: "radial-gradient(rgba(255,255,255,.4) 1px, transparent 1.6px) 0 0 / 10px 10px, #C7D5EA",
  /** 방 사이 문 */
  door: "#EFE6D3",
} as const;

const abs = (style: CSSProperties): CSSProperties => ({ position: "absolute", ...style });

/** 방 하나: 위쪽 벽 띠 + 바닥. children은 방 기준 좌표 */
export function Room({ left, right, height, floor, border, children }: { left: number; right: number; height: number; floor: string; border?: string; children?: ReactNode }) {
  return (
    <div className="overflow-hidden rounded-lg" style={abs({ left, width: right - left, top: FRAME, height: height - FRAME * 2, background: floor, border, boxSizing: "border-box" })}>
      <div style={abs({ left: 0, right: 0, top: 0, height: WALL_H, background: WALL, borderBottom: `4px solid ${WALL_EDGE}` })} />
      {children}
    </div>
  );
}

const BOOKS =
  "repeating-linear-gradient(90deg,#D9534F 0 6px,#5B8DD6 6px 11px,#F2C230 11px 15px,#6BAF5B 15px 21px,#9B6BC9 21px 25px,#E8833A 25px 31px,#4FA3A0 31px 36px)";

function Bookshelf({ left, top, width = 100, height = 58 }: { left: number; top: number; width?: number; height?: number }) {
  return (
    <div style={abs({ left, top, width, height, background: WOOD, padding: 3, display: "flex", flexDirection: "column", gap: 3, borderRadius: 3, boxSizing: "border-box" })}>
      {[0, 1, 2].map((i) => (
        <div key={i} style={{ flex: 1, background: BOOKS, backgroundPosition: `${i * 13}px 0`, backgroundColor: "#5C3A1A", borderRadius: 1 }} />
      ))}
    </div>
  );
}

export function Clock({ left, top }: { left: number; top: number }) {
  return (
    <svg style={abs({ left, top })} width="22" height="22" viewBox="0 0 22 22">
      <circle cx="11" cy="11" r="9.5" fill="#FFFDF8" stroke="#22283A" strokeWidth="2" />
      <path d="M11 5.5V11l3.5 2" stroke="#22283A" strokeWidth="1.6" fill="none" strokeLinecap="round" />
    </svg>
  );
}

function Window({ left, top, width = 130 }: { left: number; top: number; width?: number }) {
  const pane: CSSProperties = { flex: 1, background: "linear-gradient(160deg,#D5EDFA 0 30%,#A9D3EE 30% 34%,#BFE0F5 34%)" };
  return (
    <div style={abs({ left, top, width, height: 44, display: "flex", gap: 4, padding: 4, background: "#F4F1EA", borderRadius: 3, boxSizing: "border-box" })}>
      <div style={pane} />
      <div style={pane} />
    </div>
  );
}

function Whiteboard({ left, top }: { left: number; top: number }) {
  return (
    <svg style={abs({ left, top })} width="108" height="46" viewBox="0 0 108 46">
      <rect x="1" y="1" width="106" height="44" rx="2" fill="#FFFFFF" stroke="#C9CED6" strokeWidth="2" />
      <rect x="12" y="24" width="8" height="14" fill="#6BAF5B" />
      <rect x="23" y="14" width="8" height="24" fill="#E8833A" />
      <rect x="34" y="20" width="8" height="18" fill="#5B8DD6" />
      {[14, 22, 30].map((y) => (
        <line key={y} x1="52" y1={y} x2={y === 30 ? 84 : 96} y2={y} stroke="#8A93A6" strokeWidth="2" strokeLinecap="round" />
      ))}
    </svg>
  );
}

function FilingCabinet({ left, top }: { left: number; top: number }) {
  return (
    <div style={abs({ left, top, width: 30, height: 52, background: "#A9AFB8", borderRadius: 3, display: "flex", flexDirection: "column", gap: 2, padding: 3, boxSizing: "border-box" })}>
      {[0, 1, 2].map((i) => (
        <div key={i} style={{ flex: 1, background: "#BEC3CB", borderRadius: 2, display: "flex", justifyContent: "center", alignItems: "center" }}>
          <div style={{ width: 10, height: 2, background: "#6E7480", borderRadius: 1 }} />
        </div>
      ))}
    </div>
  );
}

function Boxes({ left, top }: { left: number; top: number }) {
  const box = (l: number, t: number, w: number): CSSProperties => abs({ left: l, top: t, width: w, height: 20, background: "#D9A867", border: "1px solid #B98745", borderRadius: 2, boxSizing: "border-box" });
  return (
    <div style={abs({ left, top, width: 32, height: 40 })}>
      <div style={box(0, 20, 32)} />
      <div style={box(6, 2, 24)} />
    </div>
  );
}

/** Back Room 위쪽 벽: 책장 2 · 창문 · 화이트보드 · 시계 · 서류함 (좁으면 몇 개를 뺌) */
export function BackWall({ width }: { width: number }) {
  return (
    <>
      <Bookshelf left={14} top={10} />
      {width > 610 && <Bookshelf left={126} top={10} />}
      {width > 500 && <Window left={width - 370} top={14} />}
      {width > 330 && <Whiteboard left={width - 214} top={14} />}
      <Clock left={width - 84} top={20} />
      <FilingCabinet left={width - 46} top={WALL_H - 50} />
      <Boxes left={14} top={WALL_H - 18} />
    </>
  );
}

function VendingMachine({ left }: { left: number }) {
  return (
    <svg style={abs({ left, top: WALL_H - 66 })} width="42" height="78" viewBox="0 0 42 78">
      <rect x="1" y="1" width="40" height="76" rx="3" fill="#E9EDF2" stroke="#C3C9D2" />
      <rect x="5" y="6" width="23" height="46" rx="1.5" fill="#2F3B52" />
      {[0, 1, 2, 3].map((r) => [0, 1, 2].map((c) => <rect key={`${r}${c}`} x={8 + c * 7} y={10 + r * 10} width="4" height="7" rx="1" fill={["#E85D5D", "#F2C230", "#6BAF5B", "#5B8DD6"][(r + c) % 4]} />))}
      <rect x="31" y="10" width="6" height="10" rx="1" fill="#7FB3E8" />
      <rect x="31" y="24" width="6" height="3" rx="1" fill="#8A93A6" />
      <rect x="7" y="60" width="28" height="9" rx="1.5" fill="#22283A" />
    </svg>
  );
}

function WaterCooler({ left }: { left: number }) {
  return (
    <svg style={abs({ left, top: WALL_H - 44 })} width="24" height="56" viewBox="0 0 24 56">
      <rect x="5" y="1" width="14" height="18" rx="5" fill="#9CCBEA" stroke="#7FB3E0" />
      <rect x="2" y="18" width="20" height="37" rx="2" fill="#F4F6F9" stroke="#C9CED6" />
      <circle cx="8" cy="27" r="1.8" fill="#E85D5D" />
      <circle cx="16" cy="27" r="1.8" fill="#5B8DD6" />
    </svg>
  );
}

function CoffeeCounter({ left }: { left: number }) {
  return (
    <div style={abs({ left, top: WALL_H - 30, width: 56, height: 40 })}>
      <div style={abs({ left: 6, top: -14, width: 16, height: 15, background: "#2F3644", borderRadius: 2 })}>
        <div style={abs({ left: 5, top: 4, width: 6, height: 3, background: "#E85D5D", borderRadius: 1 })} />
      </div>
      <div style={abs({ left: 30, top: -7, width: 7, height: 8, background: "#FFFFFF", borderRadius: "1px 1px 3px 3px" })} />
      <div style={abs({ left: 40, top: -7, width: 7, height: 8, background: "#FFFFFF", borderRadius: "1px 1px 3px 3px" })} />
      <div style={abs({ inset: 0, background: "#B98A5A", borderRadius: 3, display: "flex", gap: 3, padding: 4, boxSizing: "border-box" })}>
        <div style={{ flex: 1, border: "1.5px solid #9C7246", borderRadius: 2 }} />
        <div style={{ flex: 1, border: "1.5px solid #9C7246", borderRadius: 2 }} />
      </div>
    </div>
  );
}

function Fridge({ left }: { left: number }) {
  return (
    <div style={abs({ left, top: WALL_H - 70, width: 32, height: 82, background: "#F4F6F9", border: "2px solid #C9CED6", borderRadius: 4, boxSizing: "border-box" })}>
      <div style={abs({ left: 0, right: 0, top: 26, height: 2, background: "#C9CED6" })} />
      <div style={abs({ left: 4, top: 10, width: 2, height: 10, background: "#8A93A6", borderRadius: 1 })} />
      <div style={abs({ left: 4, top: 34, width: 2, height: 16, background: "#8A93A6", borderRadius: 1 })} />
    </div>
  );
}

/** 복도 위쪽 벽: 자판기 · 정수기 · 커피 선반 · 시계 · 냉장고 · 휴지통 */
export function HallWall({ width }: { width: number }) {
  return (
    <>
      {width > 70 && <VendingMachine left={8} />}
      {width > 110 && <WaterCooler left={56} />}
      {width > 175 && <CoffeeCounter left={86} />}
      {width > 150 && <Clock left={width - 68} top={8} />}
      {width > 140 && <Fridge left={width - 42} />}
      {width > 140 && <div style={abs({ left: width - 34, top: WALL_H + 18, width: 14, height: 17, background: "#9AA0AA", borderRadius: "2px 2px 4px 4px" })} />}
    </>
  );
}

function CardReader({ left }: { left: number }) {
  return (
    <div style={abs({ left, top: 28, width: 15, height: 24, background: "#2F3644", borderRadius: 3 })}>
      <div style={abs({ left: 3, top: 4, width: 9, height: 6, background: "#7FB3E8", borderRadius: 1 })} />
    </div>
  );
}

function Painting({ left }: { left: number }) {
  return (
    <svg style={abs({ left, top: 12 })} width="96" height="48" viewBox="0 0 96 48">
      <rect x="0" y="0" width="96" height="48" rx="2" fill={WOOD} />
      <rect x="5" y="5" width="86" height="38" fill="#CFE8F5" />
      <circle cx="70" cy="16" r="5" fill="#F2C230" />
      <ellipse cx="38" cy="43" rx="30" ry="18" fill="#6BAF5B" />
      <rect x="5" y="38" width="86" height="5" fill="#86C06A" />
    </svg>
  );
}

/** Front Room 위쪽 벽: 출입 카드 리더 · 그림 액자 · 책장 */
export function FrontWall({ width }: { width: number }) {
  return (
    <>
      <CardReader left={22} />
      {width > 240 && <Painting left={Math.round(width * 0.3)} />}
      {width > 180 && <Bookshelf left={width - 108} top={10} width={94} />}
    </>
  );
}

/** Front Room 안쪽 러그 (카펫 위 연한 파랑) */
export function FrontRug({ height }: { height: number }) {
  return <div className="rounded-2xl" style={abs({ left: 22, right: 22, top: WALL_H + 22, height: height - FRAME * 2 - WALL_H - 44, background: "#AFC1DD", border: "2px solid #9CB1D3" })} />;
}

export function Plant({ x, y }: { x: number; y: number }) {
  return (
    <svg style={abs({ left: x, top: y })} width="28" height="38" viewBox="0 0 28 38">
      <path d="M7 24h14l-2 13H9z" fill="#B8754A" />
      <ellipse cx="14" cy="14" rx="7" ry="11" fill="#4E8C38" />
      <ellipse cx="7" cy="17" rx="6" ry="8" fill="#5E9E45" />
      <ellipse cx="21" cy="17" rx="6" ry="8" fill="#73B356" />
    </svg>
  );
}

/** 책상 의자 등받이 — 자리에 있으면 남색, 비어 있으면 회색 */
export function DeskChair({ x, y, occupied }: { x: number; y: number; occupied: boolean }) {
  return <div style={abs({ left: x - 15, top: y - 50, width: 30, height: 34, background: occupied ? "#3F4B6B" : "#9AA0AA", borderRadius: "12px 12px 4px 4px", zIndex: Math.round(y) - 30 })} />;
}

/** 책상: 사람보다 앞에 그려 앉은 사람의 아랫몸을 가림. 노트북은 일하는 중이면 깜빡임 */
export function Desk({ x, y, name, working }: { x: number; y: number; name?: string; working: boolean }) {
  return (
    <div style={abs({ left: x - 40, top: y - 22, width: 80, height: 28, background: "#C9A27A", borderRadius: 4, boxShadow: "inset 0 -4px 0 #AD8660", zIndex: Math.round(y) + 3 })}>
      <div style={abs({ left: 9, top: 5, width: 9, height: 11, background: "#FFFFFF", borderRadius: 1, transform: "rotate(-8deg)" })} />
      <div className={working ? "of-mon-on" : undefined} style={abs({ left: 48, top: -12, width: 24, height: 16, background: "#2F3644", borderRadius: 2, borderBottom: "3px solid #22283A" })} />
      <div className="whitespace-nowrap" style={abs({ left: "50%", bottom: 2, transform: "translateX(-50%)", fontSize: 9, color: "#5B3F22" })}>{name}</div>
    </div>
  );
}

/** 복합기 (Back Room 빈 칸) */
export function Printer({ x, y }: { x: number; y: number }) {
  return (
    <div style={abs({ left: x - 32, top: y - 34, width: 64, height: 54, zIndex: Math.round(y) })}>
      <div style={abs({ left: 14, top: 0, width: 36, height: 8, background: "#FFFFFF", border: "1px solid #D5D9E0", borderRadius: 1 })} />
      <div style={abs({ left: 0, top: 6, width: 64, height: 32, background: "#E6E9EE", border: "1px solid #C3C9D2", borderRadius: 4, boxSizing: "border-box" })}>
        <div style={abs({ left: 12, top: 8, width: 40, height: 5, background: "#2F3644", borderRadius: 1 })} />
      </div>
      <div className="whitespace-nowrap" style={abs({ left: "50%", top: 41, transform: "translateX(-50%)", fontSize: 9, color: "#5B3F22" })}>복합기</div>
    </div>
  );
}

/** Front Room 한 자리: 제시하는 사람의 분홍 안락의자 · 테이블(서류 2 + 노트북) · 감사관 의자. 테이블은 두 사람 사이 폭에 맞춤 */
export function FrontSeat({ table, presenter, auditor }: { table: { x: number; y: number }; presenter: { x: number; y: number }; auditor: { x: number; y: number } }) {
  const tw = Math.max(44, Math.min(128, auditor.x - presenter.x - 64));
  const wide = tw >= 100;
  return (
    <>
      <div style={abs({ left: presenter.x - 20, top: presenter.y - 40, width: 40, height: 40, background: "#F4A9B8", borderRadius: 12, boxShadow: "inset 0 -6px 0 #E38EA1, inset 0 0 0 4px #EE9DAE", zIndex: Math.round(presenter.y) - 30 })} />
      <div style={abs({ left: auditor.x - 15, top: auditor.y - 52, width: 30, height: 38, background: WALL, borderRadius: "10px 10px 4px 4px", zIndex: Math.round(auditor.y) - 30 })} />
      <div style={abs({ left: table.x - tw / 2, top: table.y - 28, width: tw, height: 38, background: "#A8714A", borderRadius: 14, boxShadow: "inset 0 -5px 0 #8C5C3A", zIndex: Math.round(table.y), display: "flex", justifyContent: "center", gap: wide ? 20 : 6, paddingTop: 10, boxSizing: "border-box" })}>
        {wide && <div style={{ width: 16, height: 12, background: "#FFFFFF", borderRadius: 2 }} />}
        <div style={{ width: 16, height: 12, background: "#2F3644", borderRadius: 2 }} />
        <div style={{ width: 16, height: 12, background: "#FFFFFF", borderRadius: 2 }} />
      </div>
    </>
  );
}

/** Front Room 왼쪽 아래 스탠드 탁자 */
export function LampTable({ x, y }: { x: number; y: number }) {
  return (
    <svg style={abs({ left: x, top: y })} width="32" height="34" viewBox="0 0 32 34">
      <path d="M10 2h12l3 9H7z" fill="#F4E7C5" />
      <rect x="15" y="11" width="2" height="8" fill="#8A7C66" />
      <rect x="1" y="19" width="30" height="14" rx="2" fill="#8C5C3A" />
    </svg>
  );
}

/** 복도 벤치 (복도 폭에 맞춤) */
export function Bench({ x, y, width }: { x: number; y: number; width: number }) {
  const w = Math.max(30, Math.min(100, width - 24));
  return (
    <div style={abs({ left: x - w / 2, top: y, width: w, height: 16 })}>
      <div style={abs({ left: 0, top: 0, width: w, height: 9, background: "#7B6E5A", borderRadius: 3 })} />
      <div style={abs({ left: 8, top: 8, width: 4, height: 8, background: "#5E5444" })} />
      <div style={abs({ right: 8, top: 8, width: 4, height: 8, background: "#5E5444" })} />
    </div>
  );
}
