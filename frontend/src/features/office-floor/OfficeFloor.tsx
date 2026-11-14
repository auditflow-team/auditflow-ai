// Command Center 하단 사무실 애니메이션 (담당: 유수환, 2026-11-09)
// 위에서 내려다본 열린 사무실: Back Room 러그(책상 1인 1개) · 복도(입장 대기) · Front Room(감사관 테이블).
// 누가 어디서 무엇을 하는지는 scene.ts 규칙이 데이터로 정하고, 이 파일은 그리고 걷게만 합니다.
// 캐릭터는 PPT 디자인(노란 머리 · 둥근 몸통 · 감사관 모자와 줄무늬). 외부 그림 파일 없이 SVG로 그립니다.
import { useEffect, useMemo, useRef, useState } from "react";
import type { FloorActor, Look } from "./scene";
import { computeLayout, walkPath, type FloorLayout, type Point } from "./layout";

const BODY: Record<Look, string> = {
  WORKING: "#8BBF5A",
  WAITING: "#A9CF85",
  REVIEWER: "#3C5A8C",
  MOVING: "#F08A3C",
  AUDITOR: "#3C5A8C",
};
const SPEED = 0.075; // px / ms
const FIG_H = 58;
const BUBBLE_GAP = 62;

const CSS = `
.of-walk .of-l1{animation:of-sw .5s ease-in-out infinite alternate}
.of-walk .of-l2{animation:of-sw .5s ease-in-out infinite alternate-reverse}
.of-walk .of-bd{animation:of-bb .25s ease-in-out infinite alternate}
.of-leg{transform-box:fill-box;transform-origin:50% 0}
.of-flip svg{transform:scaleX(-1)}
.of-mon-on{animation:of-blink 1.4s steps(1) infinite}
@keyframes of-sw{from{transform:rotate(-8deg)}to{transform:rotate(8deg)}}
@keyframes of-bb{from{transform:translateY(0)}to{transform:translateY(-1.5px)}}
@keyframes of-blink{0%{background:#7fb3e8}50%{background:#3a3f4b}}
@media (prefers-reduced-motion:reduce){.of-walk .of-l1,.of-walk .of-l2,.of-walk .of-bd,.of-mon-on{animation:none}}
`;

function shade(hex: string): string {
  const n = parseInt(hex.slice(1), 16);
  const f = (v: number) => Math.max(0, Math.round(v * 0.82)).toString(16).padStart(2, "0");
  return `#${f(n >> 16)}${f((n >> 8) & 255)}${f(n & 255)}`;
}

/** PPT 캐릭터 한 명. Command Center 상태 칸에서도 씀 (생김새만 필요) */
export function Figure({ actor }: { actor: Pick<FloorActor, "look" | "kind" | "carrying"> }) {
  const body = BODY[actor.look];
  const auditor = actor.kind === "AUDITOR";
  const leg = auditor ? "#2f3d5c" : shade(body);
  return (
    <svg width="36" height={FIG_H} viewBox={`0 0 36 ${FIG_H}`} aria-hidden style={{ display: "block", overflow: "visible" }}>
      <rect className="of-leg of-l1" x="12" y="38" width="6" height="16" rx="3" fill={leg} />
      <rect className="of-leg of-l2" x="18" y="38" width="6" height="16" rx="3" fill={leg} />
      <g className="of-bd">
        <rect x="7" y="20" width="22" height="25" rx="9" fill={body} />
        {auditor && [11, 15, 19, 23, 27].map((x) => <line key={x} x1={x} y1="21" x2={x} y2="44" stroke="#9fb0cf" strokeWidth="1.1" />)}
        <circle cx="18" cy="11" r="9" fill="#F5C518" />
        <circle cx="15" cy="8" r="2.5" fill="#FFE27A" />
        {auditor && (
          <>
            <ellipse cx="18" cy="5.5" rx="10" ry="2.4" fill="#2b2b2b" />
            <rect x="11.5" y="-2" width="13" height="8" rx="4" fill="#2b2b2b" />
          </>
        )}
        {actor.carrying && (
          <>
            <rect x="4" y="28" width="16" height="11" rx="2" fill="#F5B53D" />
            <rect x="4" y="28" width="16" height="3" rx="1.5" fill="#E09A1F" />
          </>
        )}
      </g>
    </svg>
  );
}

interface Walker {
  x: number;
  y: number;
  path: Point[];
  dest: Point;
  dir: 1 | -1;
}

/** 장면 → 각자 가야 할 자리 */
function targetsOf(actors: readonly FloorActor[], layout: FloorLayout): Map<string, Point> {
  const out = new Map<string, Point>();
  let hallIndex = 0;
  for (const a of actors) {
    if (a.kind === "AUDITOR") {
      const seat = layout.frontSeats.get(a.withAuditor ?? "");
      if (seat) out.set(a.id, seat.auditor);
      continue;
    }
    const desk = layout.desks.get(a.id);
    if (a.zone === "FRONT") {
      const seat = layout.frontSeats.get(a.withAuditor ?? "");
      if (seat) {
        out.set(a.id, seat.presenter);
        continue;
      }
    }
    if (a.zone === "HALL" || a.zone === "FRONT") {
      out.set(a.id, layout.hallSpots[Math.min(hallIndex++, layout.hallSpots.length - 1)]);
      continue;
    }
    if (desk) out.set(a.id, desk);
  }
  return out;
}

export function OfficeFloor({ actors }: { actors: readonly FloorActor[] }) {
  const boxRef = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(900);
  const staffIds = useMemo(() => actors.filter((a) => a.kind === "STAFF").map((a) => a.id), [actors]);
  const auditorIds = useMemo(() => actors.filter((a) => a.kind === "AUDITOR").map((a) => a.withAuditor ?? a.id), [actors]);
  const staffKey = staffIds.join(",");
  const auditorKey = auditorIds.join(",");
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const layout = useMemo(() => computeLayout(width, staffIds, auditorIds), [width, staffKey, auditorKey]);
  const targets = useMemo(() => targetsOf(actors, layout), [actors, layout]);

  const walkers = useRef(new Map<string, Walker>());
  const els = useRef(new Map<string, HTMLDivElement>());
  const layoutRef = useRef(layout);

  useEffect(() => {
    const el = boxRef.current;
    if (!el) return;
    const ro = new ResizeObserver(() => setWidth(el.clientWidth));
    ro.observe(el);
    setWidth(el.clientWidth);
    return () => ro.disconnect();
  }, []);

  // 목적지가 바뀌면 길을 새로 계산. 너비(배치)가 바뀌면 걷지 않고 바로 자리로
  useEffect(() => {
    const relayout = layoutRef.current !== layout;
    layoutRef.current = layout;
    const reduce = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false;
    for (const [id, dest] of targets) {
      const w = walkers.current.get(id);
      if (!w || relayout || reduce) {
        walkers.current.set(id, { x: dest.x, y: dest.y, path: [], dest, dir: w?.dir ?? 1 });
      } else if (w.dest.x !== dest.x || w.dest.y !== dest.y) {
        w.path = walkPath({ x: w.x, y: w.y }, dest, layout);
        w.dest = dest;
      }
    }
    for (const id of [...walkers.current.keys()]) if (!targets.has(id)) walkers.current.delete(id);
  }, [targets, layout]);

  // 걷기 + 말풍선 겹침 비키기 (매 프레임, React 다시 그리기 없이 DOM만 갱신)
  useEffect(() => {
    let raf = 0;
    let last = performance.now();
    const frame = (now: number) => {
      const dt = Math.min(50, now - last);
      last = now;
      for (const [id, w] of walkers.current) {
        if (w.path.length) {
          const [t] = w.path;
          const dx = t.x - w.x;
          const dy = t.y - w.y;
          const d = Math.hypot(dx, dy);
          const v = SPEED * dt;
          if (Math.abs(dx) > 1) w.dir = dx < 0 ? -1 : 1;
          if (d <= v) {
            w.x = t.x;
            w.y = t.y;
            w.path.shift();
          } else {
            w.x += (dx / d) * v;
            w.y += (dy / d) * v;
          }
        }
        const el = els.current.get(id);
        if (el) {
          el.style.left = `${w.x}px`;
          el.style.top = `${w.y - FIG_H}px`;
          el.style.zIndex = String(Math.round(w.y) + 2);
          el.classList.toggle("of-walk", w.path.length > 0);
          el.classList.toggle("of-flip", w.dir < 0);
        }
      }
      declutter(walkers.current, els.current);
      raf = requestAnimationFrame(frame);
    };
    raf = requestAnimationFrame(frame);
    return () => cancelAnimationFrame(raf);
  }, []);

  const byId = new Map(actors.map((a) => [a.id, a]));
  return (
    <div ref={boxRef} className="relative w-full overflow-hidden rounded-2xl border-2 border-line" style={{ height: layout.height, background: "linear-gradient(#C2E1DE 0 30px,#F5F1E6 30px)" }}>
      <style>{CSS}</style>
      <ul className="sr-only">
        {actors.map((a) => (
          <li key={a.id}>
            {a.name}: {a.zone === "BACK" ? "Back Room" : a.zone === "HALL" ? "복도" : "Front Room"}, {a.activity}
          </li>
        ))}
      </ul>
      <div aria-hidden>
        <Rug left={layout.back.left} right={layout.back.right} height={layout.height} bg="#E3E9F2" border="2px solid #22365C" />
        <Rug left={layout.hall.left} right={layout.hall.right} height={layout.height} bg="#FFFDF8" border="2px dashed #7FB9B3" />
        <Rug left={layout.front.left} right={layout.front.right} height={layout.height} bg="#FBE7DC" border="2px solid #EB7A3C" />
        <Sign x={layout.back.left + 12} color="#22365C" title="BACK ROOM" sub="증빙 수집 · 검토" />
        <Sign x={layout.hall.left + 8} color="#2F6F69" title="복도" sub="입장 대기" />
        <Sign x={layout.front.left + 12} color="#B4521C" title="FRONT ROOM" sub="감사관 리뷰" />
        {[...layout.desks].map(([id, p]) => {
          const a = byId.get(id);
          const working = a?.zone === "BACK" && a.look === "WORKING";
          return (
            <div key={id}>
              <div className="absolute rounded-t-lg" style={{ left: p.x - 10, top: p.y - 36, width: 20, height: 16, background: "#5c6475", zIndex: Math.round(p.y) - 40 }} />
              <div className="absolute" style={{ left: p.x - 31, top: p.y - 14, width: 62, height: 24, background: "#C9A27A", borderRadius: 4, boxShadow: "inset 0 -4px 0 #AD8660", zIndex: Math.round(p.y) + 1 }}>
                <div className={working ? "of-mon-on" : undefined} style={{ position: "absolute", left: 21, top: -9, width: 20, height: 12, background: "#3a3f4b", borderRadius: 2, borderBottom: "3px solid #2a2e37" }} />
                <div className="absolute bottom-0.5 left-1/2 -translate-x-1/2 whitespace-nowrap text-[9px]" style={{ color: "#5b3f22" }}>{a?.name}</div>
              </div>
            </div>
          );
        })}
        <div className="absolute" style={{ left: (layout.hall.left + layout.hall.right) / 2 - 35, top: layout.aisleY + 26, width: 70, height: 10, background: "#8A7C66", borderRadius: 3 }} />
        {[...layout.frontSeats].map(([id, s]) => (
          <div key={id} className="absolute" style={{ left: s.table.x - 50, top: s.table.y - 24, width: 100, height: 32, background: "#B07A4E", borderRadius: 12, boxShadow: "inset 0 -5px 0 #94643E", zIndex: Math.round(s.table.y) }}>
            <div className="absolute rounded-sm bg-white" style={{ left: 18, top: 9, width: 14, height: 11 }} />
            <div className="absolute rounded-sm bg-white" style={{ right: 18, top: 9, width: 14, height: 11 }} />
          </div>
        ))}
        <Plant x={layout.back.left + 6} y={layout.height - 34} />
        <Plant x={layout.back.right - 26} y={layout.height - 34} />
        <Plant x={layout.front.right - 26} y={layout.height - 34} />
      </div>
      {actors.map((a) => (
        <div
          key={a.id}
          ref={(el) => {
            if (el) els.current.set(a.id, el);
            else els.current.delete(a.id);
          }}
          className="absolute"
          style={{ width: 36, marginLeft: -18 }}
          aria-hidden
        >
          <div
            data-bubble
            className="absolute left-1/2 -translate-x-1/2 whitespace-nowrap rounded-md px-1.5 py-0.5 text-center tabular-nums"
            style={{
              bottom: BUBBLE_GAP,
              fontSize: 9.5,
              lineHeight: 1.25,
              color: "#3d3420",
              background: a.zone === "FRONT" ? "#FFE7D6" : "#FFF6CC",
              border: `1px solid ${a.zone === "FRONT" ? "#E89A63" : "#E2C054"}`,
            }}
          >
            <b className="block font-medium" style={{ fontSize: 10 }}>{a.name}</b>
            {a.activity}
          </div>
          <div data-stem className="absolute left-1/2 w-px -translate-x-1/2" style={{ bottom: FIG_H, height: 0, background: a.zone === "FRONT" ? "#E89A63" : "#E2C054" }} />
          <Figure actor={a} />
        </div>
      ))}
    </div>
  );
}

/** 말풍선이 겹치면 위로 비켜 세우고, 가는 선으로 자기 캐릭터와 잇기 */
function declutter(walkers: Map<string, Walker>, els: Map<string, HTMLDivElement>) {
  const items: { b: HTMLElement; s: HTMLElement; x: number; w: number; h: number; top: number }[] = [];
  for (const [id, w] of walkers) {
    const el = els.get(id);
    const b = el?.querySelector<HTMLElement>("[data-bubble]");
    const s = el?.querySelector<HTMLElement>("[data-stem]");
    if (!b || !s) continue;
    const h = b.offsetHeight;
    items.push({ b, s, x: w.x, w: b.offsetWidth, h, top: w.y - FIG_H - BUBBLE_GAP - h });
  }
  items.sort((a, c) => c.top - a.top || a.x - c.x);
  const placed: { L: number; R: number; top: number; bottom: number }[] = [];
  for (const it of items) {
    const L = it.x - it.w / 2 - 2;
    const R = it.x + it.w / 2 + 2;
    let top = it.top;
    for (let moved = true, guard = 0; moved && guard < 20; guard++) {
      moved = false;
      for (const o of placed) {
        if (L < o.R && R > o.L && top < o.bottom + 2 && top + it.h > o.top - 2) {
          top = o.top - it.h - 4;
          moved = true;
        }
      }
    }
    placed.push({ L, R, top, bottom: top + it.h });
    const lift = Math.round(it.top - top);
    it.b.style.bottom = `${BUBBLE_GAP + lift}px`;
    it.s.style.height = lift > 0 ? `${BUBBLE_GAP + lift - 2}px` : "0px";
  }
}

function Rug({ left, right, height, bg, border }: { left: number; right: number; height: number; bg: string; border: string }) {
  return <div className="absolute rounded-xl" style={{ left, width: right - left, top: 30, height: height - 42, background: bg, border }} />;
}

function Sign({ x, color, title, sub }: { x: number; color: string; title: string; sub: string }) {
  return (
    <div className="absolute whitespace-nowrap rounded-md border-2 bg-surface px-1.5 py-0.5 text-[10px] font-bold leading-tight tracking-wide" style={{ left: x, top: 8, color, borderColor: "#E4DCC8" }}>
      {title}
      <span className="block font-normal tracking-normal" style={{ color: "#5E6470" }}>{sub}</span>
    </div>
  );
}

function Plant({ x, y }: { x: number; y: number }) {
  return (
    <svg className="absolute" style={{ left: x, top: y }} width="22" height="28" aria-hidden>
      <rect x="5" y="16" width="12" height="11" rx="2" fill="#B8754A" />
      <circle cx="11" cy="11" r="8" fill="#5E9E45" />
      <circle cx="6" cy="8" r="5" fill="#73B356" />
      <circle cx="16" cy="8" r="5" fill="#4E8C38" />
    </svg>
  );
}
