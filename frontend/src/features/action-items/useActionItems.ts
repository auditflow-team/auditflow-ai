import { useQuery } from "@tanstack/react-query";
import { listActionItems } from "./api";

export function useActionItems(audit_session_id: string) {
  return useQuery({ queryKey: ["action-items", audit_session_id], queryFn: () => listActionItems(audit_session_id) });
}
