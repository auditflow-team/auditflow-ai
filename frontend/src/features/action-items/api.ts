// Action Item API (제공: 유수환, contracts §3). 경로는 PROPOSED.
import { apiList } from "@/shared/api/client";
import type { ActionItem } from "@/shared/contracts";
import { MOCK_ACTION_ITEMS, mockDelay, USE_MOCK } from "@/mocks";

export async function listActionItems(audit_session_id: string): Promise<ActionItem[]> {
  if (USE_MOCK) return mockDelay(MOCK_ACTION_ITEMS);
  return (await apiList<ActionItem>(`/action-items?audit_session_id=${audit_session_id}`)).items;
}
