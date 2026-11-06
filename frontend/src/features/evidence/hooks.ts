// 증빙 패널 데이터 hook (담당: 신예림). 변경이 성공하면 증빙·오류·QA 화면을 함께 새로 불러옵니다.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import * as api from "./api";

const KEY = ["evidence"];

/** [MOCK] 검색 패널 연결 전 흉내용 검색 결과 */
export const useMockSearchResults = (actionItemId: string | null) =>
  useQuery({ queryKey: [...KEY, "mock-search", actionItemId], queryFn: () => api.listMockSearchResults(actionItemId!), enabled: !!actionItemId });

export const useEvidence = (actionItemId: string | null) =>
  useQuery({ queryKey: [...KEY, "status", actionItemId], queryFn: () => api.getEvidence(actionItemId!), enabled: !!actionItemId });

export const useTickets = (auditSessionId: string, openOnly: boolean) =>
  useQuery({ queryKey: [...KEY, "tickets", auditSessionId, openOnly], queryFn: () => api.listTickets(auditSessionId, openOnly) });

export const useQaQueue = (auditSessionId: string) =>
  useQuery({ queryKey: [...KEY, "qa", auditSessionId], queryFn: () => api.getQaQueue(auditSessionId) });

/** 모든 변경 공통: 성공하면 증빙 관련 조회를 모두 다시 불러옴 */
export function useEvidenceMutation<A, R>(fn: (args: A) => Promise<R>) {
  const qc = useQueryClient();
  return useMutation({ mutationFn: fn, onSettled: () => qc.invalidateQueries({ queryKey: KEY }) });
}
