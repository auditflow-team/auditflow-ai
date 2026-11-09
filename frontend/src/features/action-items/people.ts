// 인원 조회 (제공: 유수환, contracts §3 "인원 조회" — GET /api/v1/people, 읽기 전용).
// 화면에서 담당자·책임자 ID를 이름으로 바꾸고, 담당자 변경 창의 선택지를 만듭니다.
// 실제로 바꿀 수 있는지는 서버(POST /action-items/{id}/reassign)가 다시 확인합니다.
import { useQuery } from "@tanstack/react-query";
import { apiFetch } from "@/shared/api/client";
import type { ActionItem, ListResponse, Person } from "@/shared/contracts";
import { USE_MOCK, mockDelay } from "@/mocks";
import { jsonActorHeaders } from "@/app/actor";
import { MOCK_PEOPLE_REGISTRY } from "@/mocks/people.mock";

/** 전체 인원 (비활성 포함 — 비활성 담당자 이름도 보여야 하므로). MVP 인원은 9명이라 한 번에 받습니다. */
export async function listPeople(): Promise<Person[]> {
  if (USE_MOCK) return mockDelay(MOCK_PEOPLE_REGISTRY);
  return (await apiFetch<ListResponse<Person>>(`/people?limit=200&offset=0`, { headers: jsonActorHeaders() })).items;
}

export function usePeople() {
  return useQuery({ queryKey: ["people"], queryFn: listPeople, staleTime: 60_000 });
}

/** ID → 이름. 모르는 ID는 ID 그대로 */
export function personName(people: readonly Person[], id: string | null | undefined): string | null {
  if (!id) return null;
  return people.find((p) => p.person_id === id)?.name ?? id;
}

/**
 * 담당자 변경 창의 선택지: 그 건의 부서 · 활성 · ASSIGNEE 역할 · 지금 담당자가 아닌 사람.
 * 다른 부서로 바꾸는 경우는 TBD (contracts §9)라 같은 부서만 보여 줍니다.
 */
export function reassignCandidates(people: readonly Person[], item: Pick<ActionItem, "department_codes" | "assignee_id">): Person[] {
  const dept = item.department_codes[0];
  return people.filter((p) => p.active && p.department_code === dept && p.roles.includes("ASSIGNEE") && p.person_id !== item.assignee_id);
}
