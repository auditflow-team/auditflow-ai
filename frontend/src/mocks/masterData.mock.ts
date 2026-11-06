/**
 * ⚠️ MOCK — 마스터 데이터(증빙 유형, 부서 매핑표)의 프론트 복사본입니다.
 * 내용은 backend/app/master_data.py와 같습니다 (2026-11-05 확정, 코드 12개).
 * 백엔드 API가 생기기 전까지 화면과 MOCK 서버가 이 값을 씁니다. 바꿀 때는 두 파일을 함께 바꿉니다.
 * 실제 부서 매핑은 백엔드의 Python 규칙이 결정합니다 (contracts §0-4). 형식 확정 2026-11-05 (docs/master-data.md).
 */

export interface EvidenceTypeOption {
  code: string;
  label: string;
  /** MOCK 추출용 키워드 — 실제 추출은 백엔드 LLM(GPT-4o-mini) */
  keywords: string[];
}

export const MOCK_EVIDENCE_TYPES: EvidenceTypeOption[] = [
  { code: "VALIDATION", label: "Validation", keywords: ["validation", "밸리데이션", "검증 보고"] },
  { code: "STABILITY", label: "Stability", keywords: ["stability", "안정성"] },
  { code: "DEVIATION", label: "Deviation", keywords: ["deviation", "일탈"] },
  { code: "CHANGE_CONTROL", label: "변경관리", keywords: ["변경관리", "변경 요청", "change control", "chg-"] },
  { code: "SOP", label: "SOP", keywords: ["sop", "절차서"] },
  { code: "CAPA", label: "CAPA", keywords: ["capa", "시정", "예방조치"] },
  { code: "MBR", label: "MBR", keywords: ["mbr", "제조기록", "batch record", "배치 기록"] },
  { code: "QI", label: "QI", keywords: ["qi", "품질 이슈", "quality issue"] },
  { code: "COA", label: "CoA", keywords: ["coa", "시험성적서", "certificate of analysis"] },
  { code: "TRAINING", label: "교육 기록", keywords: ["교육 기록", "교육기록", "training"] },
  { code: "CALIBRATION", label: "교정 기록", keywords: ["교정 기록", "교정 성적서", "calibration"] },
  { code: "OTHER", label: "기타", keywords: [] }, // 추출 키워드 없음 — 사용자가 직접 고를 때만
];

export const MOCK_DEPARTMENTS: Record<string, string> = {
  QA: "QA",
  VALIDATION: "Validation",
  PRODUCTION: "생산",
};

/** 증빙 유형 → 담당 부서 (MOCK 매핑표) */
export const MOCK_DEPARTMENT_RULES: Record<string, string> = {
  VALIDATION: "VALIDATION",
  STABILITY: "VALIDATION",
  DEVIATION: "QA",
  CHANGE_CONTROL: "QA",
  SOP: "QA",
  CAPA: "QA",
  MBR: "PRODUCTION",
  QI: "QA",
  COA: "PRODUCTION",
  TRAINING: "PRODUCTION",
  CALIBRATION: "VALIDATION",
  OTHER: "QA",
};

/** 매핑에 없는 코드·빈 코드 → QA (backend FALLBACK_DEPARTMENT와 같음) */
export const MOCK_FALLBACK_DEPARTMENT = "QA";

/** 증빙 코드 1개 → 부서 (backend departments_for와 같은 표) */
export const departmentOf = (code: string) => MOCK_DEPARTMENT_RULES[code] ?? MOCK_FALLBACK_DEPARTMENT;
/** 증빙 코드 목록 → 부서 목록 (중복 없이, 처음 나온 순서) */
export const departmentsOf = (codes: string[]) => [...new Set(codes.map(departmentOf))];

export const evidenceLabel = (code: string) => MOCK_EVIDENCE_TYPES.find((t) => t.code === code)?.label ?? code;
export const departmentLabel = (code: string) => MOCK_DEPARTMENTS[code] ?? code;
