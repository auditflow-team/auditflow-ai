// ⚠️ MOCK — 인원 등록표 (GET /api/v1/people 대신, 담당: 유수환)
import type { Person } from "@/shared/contracts";

/** ⚠️ MOCK — backend/app/demo_people.py(시드)와 같아야 합니다. 바꿀 때는 두 파일을 함께 바꿉니다. */
export const MOCK_PEOPLE_REGISTRY: Person[] = [
  { person_id: "head-1", name: "최현우", department_code: "QA", roles: ["QA_HEAD", "REVIEWER", "QA"], reviewer_id: null, active: true },
  { person_id: "lead-1", name: "서지우", department_code: "QA", roles: ["BACK_ROOM_LEAD", "SCHEDULER"], reviewer_id: null, active: true },
  { person_id: "qa-1", name: "이서연", department_code: "QA", roles: ["REVIEWER", "QA"], reviewer_id: "head-1", active: true },
  { person_id: "qa-2", name: "박민준", department_code: "QA", roles: ["ASSIGNEE"], reviewer_id: "qa-1", active: true },
  { person_id: "scribe-1", name: "윤재민", department_code: "QA", roles: ["SCRIBE"], reviewer_id: null, active: true },
  { person_id: "prd-1", name: "한지호", department_code: "PRODUCTION", roles: ["ASSIGNEE"], reviewer_id: "prd-2", active: true },
  { person_id: "prd-2", name: "오수아", department_code: "PRODUCTION", roles: ["REVIEWER"], reviewer_id: null, active: true },
  { person_id: "val-1", name: "김도윤", department_code: "VALIDATION", roles: ["ASSIGNEE"], reviewer_id: "qa-1", active: true },
  { person_id: "val-2", name: "정하은", department_code: "VALIDATION", roles: ["ASSIGNEE"], reviewer_id: "qa-1", active: true },
];
