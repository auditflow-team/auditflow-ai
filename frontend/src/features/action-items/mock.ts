// ⚠️ MOCK — 담당자 변경 UI 개발용 합성 인원. 실제 권한 판단은 백엔드가 다시 수행합니다.
import type { PersonSummary } from "./api";

export const MOCK_ASSIGNMENT_PEOPLE: PersonSummary[] = [
  { person_id: "head-1", name: "최현우", department_code: "QA", roles: ["QA_HEAD", "REVIEWER", "QA"], reviewer_id: null, active: true },
  { person_id: "qa-1", name: "이서연", department_code: "QA", roles: ["REVIEWER", "QA"], reviewer_id: "head-1", active: true },
  { person_id: "prd-2", name: "오수아", department_code: "PRODUCTION", roles: ["REVIEWER"], reviewer_id: null, active: true },
  { person_id: "qa-2", name: "박민준", department_code: "QA", roles: ["ASSIGNEE"], reviewer_id: "qa-1", active: true },
  { person_id: "val-1", name: "김도윤", department_code: "VALIDATION", roles: ["ASSIGNEE"], reviewer_id: "qa-1", active: true },
  // [MOCK 시연] A-02는 비활성 담당자, A-01은 val-3를 후보로 보여 줍니다.
  { person_id: "val-2", name: "정하은", department_code: "VALIDATION", roles: ["ASSIGNEE"], reviewer_id: "qa-1", active: false },
  { person_id: "val-3", name: "강민서", department_code: "VALIDATION", roles: ["ASSIGNEE"], reviewer_id: "qa-1", active: true },
  { person_id: "prd-1", name: "한지호", department_code: "PRODUCTION", roles: ["ASSIGNEE"], reviewer_id: "prd-2", active: true },
  { person_id: "scribe-1", name: "윤재민", department_code: "QA", roles: ["SCRIBE"], reviewer_id: null, active: true },
  { person_id: "lead-1", name: "서지우", department_code: "QA", roles: ["BACK_ROOM_LEAD", "SCHEDULER"], reviewer_id: null, active: true },
];
