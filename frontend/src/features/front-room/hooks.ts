import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { MockMessage } from "@/mocks";
import { createAuditRequest, listAuditors, listMessages, sendMessage } from "./api";

export function useMessages() {
  return useQuery({ queryKey: ["messages"], queryFn: listMessages });
}

export function useAuditors() {
  return useQuery({ queryKey: ["auditors"], queryFn: listAuditors, staleTime: Infinity });
}

export function useSendMessage() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (v: { text: string; auditor_code: string | null }) => sendMessage(v.text, v.auditor_code),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["messages"] }),
  });
}

export function useCreateAuditRequest() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (v: { message: MockMessage; auditor_id: string; auditor_code: string | null }) => createAuditRequest(v.message, v.auditor_id, v.auditor_code),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["messages"] });
      qc.invalidateQueries({ queryKey: ["action-items"] });
    },
  });
}
