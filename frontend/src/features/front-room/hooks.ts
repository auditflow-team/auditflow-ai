import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { MockMessage } from "@/mocks";
import { createAuditRequest, listMessages, sendMessage } from "./api";

export function useMessages() {
  return useQuery({ queryKey: ["messages"], queryFn: listMessages });
}

export function useSendMessage() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (v: { author: string; text: string }) => sendMessage(v.author, v.text),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["messages"] }),
  });
}

export function useCreateAuditRequest() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (m: MockMessage) => createAuditRequest(m),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["messages"] });
      qc.invalidateQueries({ queryKey: ["action-items"] });
    },
  });
}
