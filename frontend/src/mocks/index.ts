/**
 * ⚠️ MOCK — 백엔드 API가 준비되기 전 화면 작업용 가짜 데이터입니다. (CLAUDE.md §15)
 * 담당: 유수환. 값은 기획 PPT 예시(FDA Mock Audit · Day 2)를 따른 합성 데이터입니다.
 * 실제 API가 생기면 각 feature의 api.ts에서 USE_MOCK을 false로 바꾸고 이 파일 의존을 제거합니다.
 */
import type { ActionItem } from "@/shared/contracts";

export const USE_MOCK = true;

/** 가짜 지연 — 로딩 상태를 화면에서 확인하기 위함 */
export const mockDelay = <T,>(value: T, ms = 200) => new Promise<T>((r) => setTimeout(() => r(value), ms));

export const MOCK_SESSION = {
  audit_session_id: "00000000-0000-4000-8000-000000000001",
  name: "FDA Mock Audit",
  day: 2,
  now: "11:31",
};

const REQ = "00000000-0000-4000-8000-0000000000a1";
const base = { audit_session_id: MOCK_SESSION.audit_session_id, audit_request_id: REQ };

// 부서 코드·증빙 유형 코드는 마스터 데이터 형식이 TBD라 예시 값입니다.
export const MOCK_ACTION_ITEMS: ActionItem[] = [
  { ...base, id: "00000000-0000-4000-8000-0000000000b1", title: "Validation Report", description: "2025-07 원자재 변경 관련 Validation Report", evidence_type_codes: ["VALIDATION_REPORT"], status: "COLLECTING", department_codes: ["QA"], source: "LLM" },
  { ...base, id: "00000000-0000-4000-8000-0000000000b2", title: "Stability Test", description: "변경 원자재 안정성 시험 자료", evidence_type_codes: ["STABILITY_TEST"], status: "ASSIGNED", department_codes: ["RD"], source: "LLM" },
  { ...base, id: "00000000-0000-4000-8000-0000000000b3", title: "Deviation 기록", description: "해당 변경 관련 일탈 여부", evidence_type_codes: ["DEVIATION"], status: "DRAFT", department_codes: [], source: "LLM" },
  { ...base, id: "00000000-0000-4000-8000-0000000000b4", title: "교육 기록", description: "교육훈련 기록", evidence_type_codes: ["TRAINING_RECORD"], status: "AUDIT_READY", department_codes: ["HR"], source: "MANUAL" },
];

export interface MockMessage {
  id: string;
  author: string;
  time: string;
  text: string;
  audit_request_id?: string;
}

export const MOCK_MESSAGES: MockMessage[] = [
  { id: "m1", author: "Scribe", time: "10:42", text: "감사관 요청 — 2025년 7월 변경 원자재의 Validation Report, Stability Test, 관련 Deviation", audit_request_id: REQ },
  { id: "m2", author: "Host", time: "10:43", text: "Validation Report부터 확인 후 보여드리겠습니다" },
  { id: "m3", author: "Scribe", time: "11:31", text: "VR-0412 리뷰 시작 · 담당 A 입실" },
];

/** Room 현황 — 계약에 없는 유수환 화면 전용 데이터 */
export type RoomLocation = "BACK_ROOM" | "HALLWAY" | "FRONT_ROOM";
export const MOCK_PEOPLE: { id: string; name: string; location: RoomLocation; activity: string }[] = [
  { id: "A", name: "담당 A", location: "FRONT_ROOM", activity: "대응 중 · VR-0412" },
  { id: "B", name: "담당 B", location: "BACK_ROOM", activity: "대기" },
  { id: "C", name: "담당 C", location: "BACK_ROOM", activity: "문서 작업" },
  { id: "D", name: "담당 D", location: "HALLWAY", activity: "T-10" },
  { id: "Q", name: "QA 책임자 Q", location: "BACK_ROOM", activity: "검토" },
];

/** Ready & Schedule — API TBD (contracts §3.3) */
export interface MockSlot { id: string; auditor: "감사관 1" | "감사관 2"; start: string; minutes: number; label: string; kind: "FIXED" | "NEW" | "BREAK" }
export const MOCK_SCHEDULE: MockSlot[] = [
  { id: "s1", auditor: "감사관 1", start: "10:30", minutes: 30, label: "교육훈련 기록 리뷰", kind: "FIXED" },
  { id: "s2", auditor: "감사관 2", start: "10:30", minutes: 60, label: "생산 현장 투어", kind: "FIXED" },
  { id: "s3", auditor: "감사관 1", start: "11:30", minutes: 30, label: "VR-0412 리뷰 · 담당 A", kind: "NEW" },
  { id: "s5", auditor: "감사관 1", start: "12:00", minutes: 60, label: "점심", kind: "BREAK" },
  { id: "s6", auditor: "감사관 2", start: "12:00", minutes: 60, label: "점심", kind: "BREAK" },
  { id: "s7", auditor: "감사관 1", start: "13:00", minutes: 30, label: "STB-0107 리뷰 · 담당 B", kind: "NEW" },
  { id: "s8", auditor: "감사관 2", start: "13:00", minutes: 30, label: "생산 책임자 인터뷰", kind: "FIXED" },
];
