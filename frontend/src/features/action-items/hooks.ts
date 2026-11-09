import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { ScopeField } from "@/shared/contracts";
import { addManualActionItem, confirmActionItem, listActionItems, listPeople, reassignActionItem, updateActionItem, type ActionItemPatch, type ReassignActionItemInput } from "./api";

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

export function useAddManualActionItem() {
  const invalidate = useInvalidate();
  return useMutation({ mutationFn: (audit_request_id: string) => addManualActionItem(audit_request_id), onSuccess: invalidate });
}


export function usePeople() {
  return useQuery({ queryKey: ["people"], queryFn: listPeople, staleTime: 60_000 });
}

export function useReassignActionItem() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: reassignActionItem,
    onSuccess: async () => {
      await Promise.all([
        qc.invalidateQueries({ queryKey: KEY }),
        qc.invalidateQueries({ queryKey: ["notification-events"] }),
        qc.invalidateQueries({ queryKey: ["notification-items"] }),
      ]);
    },
  });
}
