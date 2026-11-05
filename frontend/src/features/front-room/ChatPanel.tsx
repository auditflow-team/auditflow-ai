// Front Room 대화 창: 시간순 기록 + 메시지를 감사 요청으로 등록
import { useState } from "react";
import { Send } from "lucide-react";
import { Card, CardHeader } from "@/shared/ui/card";
import { Button } from "@/shared/ui/button";
import { Badge } from "@/shared/ui/badge";
import type { MockMessage } from "@/mocks";
import { cn } from "@/shared/lib/utils";

export function ChatPanel({ messages }: { messages: MockMessage[] }) {
  const [selected, setSelected] = useState<string | null>(null);
  const [draft, setDraft] = useState("");

  return (
    <Card className="flex h-full flex-col">
      <CardHeader title="Front Room 대화" />
      <ul className="flex-1 space-y-2 overflow-auto p-4">
        {messages.map((m) => (
          <li key={m.id}>
            <button
              onClick={() => setSelected(m.id === selected ? null : m.id)}
              className={cn("w-full rounded-lg border border-line p-3 text-left text-sm", selected === m.id && "ring-2 ring-amber")}
            >
              <div className="mb-1 text-xs text-muted">{m.author} · {m.time}</div>
              <div>{m.text}</div>
              {m.audit_request_id && <Badge tone="navy" className="mt-2">감사 요청 등록됨</Badge>}
            </button>
          </li>
        ))}
      </ul>
      <div className="space-y-2 border-t border-line p-3">
        {/* TODO: POST /api/v1/audit-requests 연결 (미구현) */}
        <Button variant="outline" size="sm" disabled={!selected}>선택한 메시지를 감사 요청으로 등록</Button>
        <div className="flex gap-2">
          <input
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            placeholder="메시지 입력…"
            className="h-9 flex-1 rounded-lg border border-line px-3 text-sm outline-none focus:border-navy"
          />
          <Button disabled><Send className="size-4" /> 전송</Button>
        </div>
      </div>
    </Card>
  );
}
