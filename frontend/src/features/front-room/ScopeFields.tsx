// 검증·검색 범위 (contracts §3.1). 2026-11-11 유수환 변경안 (검토 중 — 신예림·최윤지 확인 필요):
// - 범위 칸은 확인 화면에 보이지 않음. 자동 추출 값을 그대로 검색 필터·Rule Engine 범위로 씀 (RAG 필터 유지)
// - 추출 값이 없는 칸만 [확인] 때 '제한 없음'으로 보냄. 서버 확인(unrestricted_scope_fields)은 그대로
import { SCOPE_FIELDS, type ScopeField } from "@/shared/contracts";

export type ScopeValues = Record<ScopeField, string>;

/** 빈 칸 = 확인 때 '제한 없음'으로 보낼 칸 */
export const emptyScope = (values: ScopeValues): ScopeField[] => SCOPE_FIELDS.filter((f) => !values[f].trim());
