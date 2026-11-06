// Back Room 틀 → 패널 데이터 전달 (contracts §5-E).
// 전달 방식: React Context — 2026-11-06 유수환·최윤지·신예림 합의.
//
//  · 틀이 주는 값: audit_session_id, department_code, action_item_id, actor (contracts §5-E)
//  · 검색 → 증빙 후보: candidates / addCandidate / removeCandidate
//      - 검색 패널(최윤지)은 결과마다 "후보로 보내기"를 눌렀을 때만 addCandidate
//      - 같은 DocRef(document_id·version·sha256)는 한 번만 들어감
//      - removeCandidate는 **아직 증빙으로 등록되지 않은 후보**를 목록에서만 뺌.
//        이미 등록된 증빙을 빼는 것은 증빙 패널(신예림)의 제외 API (EVIDENCE_EXCLUDED 기록)
//      - Action Item을 바꾸면 후보 목록은 틀이 비움
//  · 후보는 "선택된 증빙"이 아님 (CONFIRMED). relevance_score는 표시·정렬 전용이며 선택 API로 보내지 않음
//
// ⚠️ 공용 파일 (ownership §6) — 바꾸려면 최윤지·신예림과 합의
import { createContext, useContext } from "react";
import type { BackRoomPanelContext, DocRef, EvidenceCandidate } from "@/shared/contracts";

export interface BackRoomFrameValue extends BackRoomPanelContext {
  /** 현재 Action Item의 증빙 후보 (등록 전) */
  candidates: EvidenceCandidate[];
  /** 후보 추가. 같은 DocRef가 이미 있거나 Action Item이 선택되지 않았으면 추가하지 않고 false */
  addCandidate: (candidate: EvidenceCandidate) => boolean;
  /** 등록 전 후보를 목록에서 뺌 */
  removeCandidate: (document: DocRef) => void;
}

export const BackRoomContext = createContext<BackRoomFrameValue | null>(null);

/** 검색 패널(최윤지)·증빙 패널(신예림)에서 사용 */
export function useBackRoomContext(): BackRoomFrameValue {
  const ctx = useContext(BackRoomContext);
  if (!ctx) throw new Error("useBackRoomContext는 BackRoomFrame 안에서만 사용할 수 있습니다");
  return ctx;
}

// ---- 순수 함수 (테스트 가능) ----

/** DocRef 세 값이 모두 같으면 같은 문서 버전 (contracts §1 DocRef) */
export const sameDocRef = (a: DocRef, b: DocRef) =>
  a.document_id === b.document_id && a.version === b.version && a.sha256 === b.sha256;

export const withCandidate = (list: EvidenceCandidate[], c: EvidenceCandidate): EvidenceCandidate[] =>
  list.some((x) => sameDocRef(x.document, c.document)) ? list : [...list, c];

export const withoutCandidate = (list: EvidenceCandidate[], doc: DocRef): EvidenceCandidate[] =>
  list.filter((x) => !sameDocRef(x.document, doc));
