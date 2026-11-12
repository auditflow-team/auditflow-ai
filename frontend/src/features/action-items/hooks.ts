import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { ScopeField } from "@/shared/contracts";
import type { ReassignBody } from "@/mocks/server.mock";
import { addManualActionItem, confirmActionItem, discardActionItem, listActionItems, reassignActionItem, updateActionItem, type ActionItemPatch } from "./api";

const KEY = ["action-items"];

export function useActionItems(audit_session_id: string) {
  return useQuery({ queryKey: [...KEY, audit_session_id], queryFn: () => listActionItems(audit_session_id) });
}

/** 성공하면 Action Item 목록을 다시 불러와 모든 화면(Command Center, Back Room)에 반영 */
function useInvalidate() {
  const qc = useQueryClient();
  return () => qc.invalidateQueries({ queryKey: KEY });
}

export function useUpdateActionItem() {
  const invalidate = useInvalidate();
  return useMutation({ mutationFn: (v: { id: string; patch: ActionItemPatch }) => updateActionItem(v.id, v.patch), onSuccess: invalidate });
}

export function useConfirmActionItem() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: (v: { id: string; unrestricted_scope_fields: ScopeField[] }) => confirmActionItem(v.id, v.unrestricted_scope_fields),
    onSuccess: invalidate,
  });
}

/** [MOCK 전용] 확인 대기 Action Item 삭제 */
export function useDiscardActionItem() {
  const invalidate = useInvalidate();
  return useMutation({ mutationFn: (id: string) => discardActionItem(id), onSuccess: invalidate });
}

export function useAddManualActionItem() {
  const invalidate = useInvalidate();
  return useMutation({ mutationFn: (audit_request_id: string) => addManualActionItem(audit_request_id), onSuccess: invalidate });
}

/** 담당자 변경. 성공하면 목록과 🔔 알림(ASSIGNEE_CHANGED)을 다시 불러옴 */
export function useReassignActionItem() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (v: { id: string; body: ReassignBody }) => reassignActionItem(v.id, v.body),
    onSettled: () => {
      qc.invalidateQueries({ queryKey: KEY });
      qc.invalidateQueries({ queryKey: ["notification-events"] });
      qc.invalidateQueries({ queryKey: ["notification-items"] });
    },
  });
}
