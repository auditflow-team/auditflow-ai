/**
 * ⚠️ MOCK — 마스터 데이터(증빙 유형, 부서 매핑표) 예시입니다.
 * 실제 데이터 형식은 contracts §9에서 TBD (유수환·신예림 합의 예정)이고,
 * 실제 부서 매핑은 백엔드의 Python 규칙이 결정합니다 (contracts §0-4).
 * 값은 합성 데이터 backend/dummy_data/ xlsx의 문서유형·담당부서 분포를 따랐습니다.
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
};

export const evidenceLabel = (code: string) => MOCK_EVIDENCE_TYPES.find((t) => t.code === code)?.label ?? code;
export const departmentLabel = (code: string) => MOCK_DEPARTMENTS[code] ?? code;
