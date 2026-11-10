/**
 * ⚠️ MOCK — 백엔드 API가 준비되기 전 화면 작업용 가짜 데이터입니다. (CLAUDE.md §15)
 * 담당: 유수환. 값은 합성 데이터 메인 시나리오(원자재 변경 CHG-2507 · 제품 P-01 · Lot L-2507)를 따릅니다.
 * 실제 API 모드: 주소에 ?api=real 을 붙여 한 번 열면 그 브라우저에서 계속 실제 API를 씁니다 (?api=mock 으로 되돌림).
 * 빌드 환경변수 VITE_USE_MOCK=false 로도 끌 수 있습니다. 둘 다 없으면 MOCK (다른 담당자 개발·테스트 기본값).
 */
import type { ActionItem, Auditor } from "@/shared/contracts";

const API_MODE_KEY = "auditflow.apiMode";

/** 화면이 실제 API를 쓸지 MOCK을 쓸지. 페이지를 불러올 때 한 번 정합니다 (바꾸면 새로고침). */
function resolveUseMock(): boolean {
  try {
    const asked = new URLSearchParams(window.location.search).get("api");
    if (asked === "real" || asked === "mock") window.localStorage.setItem(API_MODE_KEY, asked);
    const saved = window.localStorage.getItem(API_MODE_KEY);
    if (saved === "real") return false;
    if (saved === "mock") return true;
  } catch {
    // 저장소를 못 쓰는 환경 → 아래 환경변수·기본값
  }
  return import.meta.env.VITE_USE_MOCK !== "false";
}

export const USE_MOCK = resolveUseMock();

/** 가짜 지연 — 로딩 상태를 화면에서 확인하기 위함 */
export const mockDelay = <T,>(value: T, ms = 250) => new Promise<T>((r) => setTimeout(() => r(value), ms));

export const MOCK_SESSION = {
  audit_session_id: "00000000-0000-4000-8000-000000000001",
  name: "FDA Mock Audit",
  day: 1,
  now: "11:31",
};

/** 감사관 A·B — backend/scripts/seed_demo_session.py DEMO_AUDITORS 와 auditor_id가 같아야 합니다 (테스트로 확인) */
export const MOCK_AUDITORS: Auditor[] = [
  { auditor_id: "00000000-0000-4000-8000-0000000000c1", code: "A", name: "감사관 A", audit_session_id: MOCK_SESSION.audit_session_id },
  { auditor_id: "00000000-0000-4000-8000-0000000000c2", code: "B", name: "감사관 B", audit_session_id: MOCK_SESSION.audit_session_id },
];

export const MOCK_REQUEST_ID = "00000000-0000-4000-8000-0000000000a1";
const base = { audit_session_id: MOCK_SESSION.audit_session_id, audit_request_id: MOCK_REQUEST_ID };

/** 초기 상태 — 화면마다 여러 상태가 보이도록 섞어 둠 */
/** 지금부터 n분 전 (경과 시간 표시 확인용 — A-01은 1시간을 넘겨 주황색으로 보임) */
const minutesAgo = (n: number) => new Date(Date.now() - n * 60_000).toISOString();
const unassigned = { assignee_id: null, reviewer_id: null, needs_reassignment: false, row_version: 1 };

export const MOCK_ACTION_ITEMS: ActionItem[] = [
  { ...base, id: "00000000-0000-4000-8000-0000000000b1", display_no: "A-01", title: "Validation Report", description: "CHG-2507 원자재 변경 관련 Validation Report", evidence_type_codes: ["VALIDATION"], status: "COLLECTING", status_changed_at: minutesAgo(72), department_codes: ["VALIDATION"], source: "LLM", product_code: "P-01", lot_code: null, change_number: "CHG-2507", assignee_id: "val-1", reviewer_id: "qa-1", needs_reassignment: false, row_version: 3 },
  { ...base, id: "00000000-0000-4000-8000-0000000000b2", display_no: "A-02", title: "Stability Test", description: "변경 원자재 안정성 시험 자료", evidence_type_codes: ["STABILITY"], status: "ASSIGNED", status_changed_at: minutesAgo(18), department_codes: ["VALIDATION"], source: "LLM", product_code: "P-01", lot_code: null, change_number: "CHG-2507", assignee_id: "val-1", reviewer_id: "qa-1", needs_reassignment: false, row_version: 2 },
  { ...base, id: "00000000-0000-4000-8000-0000000000b3", display_no: "A-03", title: "Deviation 기록", description: "해당 변경 관련 일탈 여부", evidence_type_codes: ["DEVIATION"], status: "DRAFT", status_changed_at: minutesAgo(5), department_codes: [], source: "LLM", product_code: null, lot_code: null, change_number: "CHG-2507", ...unassigned },
];

/** Front Room 대화 — 계약에 없는 유수환 화면 전용 데이터 */
export interface MockMessage {
  id: string;
  author: string;
  created_at: string; // ISO UTC
  text: string;
  audit_request_id?: string;
}

export const MOCK_MESSAGES: MockMessage[] = [
  { id: "m1", author: "Scribe", created_at: "2026-11-05T01:42:00Z", text: "감사관 요청 — 2025년 7월 변경 원자재(CHG-2507)의 Validation Report, Stability Test, 관련 Deviation", audit_request_id: MOCK_REQUEST_ID },
  { id: "m2", author: "Host", created_at: "2026-11-05T01:43:00Z", text: "Validation Report부터 확인 후 보여드리겠습니다" },
  { id: "m3", author: "Scribe", created_at: "2026-11-05T02:05:00Z", text: "감사관 요청 — L-2507 Lot의 MBR과 관련 CAPA 기록도 보여주세요" },
];

/** Room 현황 — 계약에 없는 유수환 화면 전용 데이터. 시연 인원(demo_people.py) 이름 사용 */
export type RoomLocation = "BACK_ROOM" | "HALLWAY" | "FRONT_ROOM";
export const MOCK_PEOPLE: { id: string; name: string; location: RoomLocation; activity: string }[] = [
  { id: "val-1", name: "김도윤", location: "FRONT_ROOM", activity: "감사 중 · A-01 VR-0412" },
  { id: "val-2", name: "정하은", location: "BACK_ROOM", activity: "검토 대기 · A-02" },
  { id: "prd-1", name: "한지호", location: "BACK_ROOM", activity: "수집 중 · B-02" },
  { id: "qa-2", name: "박민준", location: "HALLWAY", activity: "T-9 · B-07" },
  { id: "qa-1", name: "이서연", location: "BACK_ROOM", activity: "검토" },
];

/**
 * Ready & Schedule MOCK 칸 — 감사관 code · KST 시각. 고정 일정·휴식(FIXED·BREAK)은
 * backend/scripts/seed_demo_session.py DEMO_FIXED_SLOTS와 같은 시간입니다. 날짜는 MOCK에서 '오늘'로 둡니다.
 */
export interface MockSlot { id: string; auditor_code: "A" | "B"; start: string; minutes: number; label: string; kind: "ACTION_ITEM" | "FIXED" | "BREAK" }
export const MOCK_SCHEDULE: MockSlot[] = [
  { id: "00000000-0000-4000-8000-0000000000d1", auditor_code: "A", start: "10:30", minutes: 30, label: "교육훈련 기록 리뷰", kind: "FIXED" },
  { id: "00000000-0000-4000-8000-0000000000d2", auditor_code: "B", start: "10:30", minutes: 60, label: "생산 현장 투어", kind: "FIXED" },
  { id: "00000000-0000-4000-8000-0000000000d3", auditor_code: "A", start: "12:00", minutes: 60, label: "점심", kind: "BREAK" },
  { id: "00000000-0000-4000-8000-0000000000d4", auditor_code: "B", start: "12:00", minutes: 60, label: "점심", kind: "BREAK" },
  { id: "00000000-0000-4000-8000-0000000000d5", auditor_code: "B", start: "13:00", minutes: 30, label: "생산 책임자 인터뷰", kind: "FIXED" },
];
