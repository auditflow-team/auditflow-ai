// Front Room 문서 제시 패널 (담당: 유수환). contracts §5-G
// 쓰는 때: 책임자 검토를 통과해 감사 대기(AUDIT_READY)가 된 건을 일정 시간에 감독관에게 보여 줄 때 (2026-11-11 목록을 감사 대기·일정 순으로)
// AUDIT_READY Action Item → 그 Action Item에 제출된 증빙 → 'PDF 열기'를 눌렀을 때만 서버 '문서 제시' API 호출.
// 공개 여부는 서버가 요청마다 Release Gate로 판정합니다. 화면은 판정하지 않고 결과(PDF 또는 막힌 이유)만 보여줍니다.
import { useMemo, useState } from "react";
import { ShieldAlert } from "lucide-react";
import { Card, CardHeader } from "@/shared/ui/card";
import { Badge } from "@/shared/ui/badge";
import { Button } from "@/shared/ui/button";
import { cn } from "@/shared/lib/utils";
import type { DocRef } from "@/shared/contracts";
import { MOCK_SESSION, USE_MOCK } from "@/mocks";
import { useActionItems } from "@/features/action-items/hooks";
import { ActionStatusBadge } from "@/features/action-items/ActionStatusBadge";
import { useEvidence } from "@/features/evidence/hooks";
import { sameDocRef } from "@/features/back-room-frame/BackRoomContext";
import { PdfEvidenceViewer, type PdfEvidence } from "@/features/pdf-viewer/PdfEvidenceViewer";
import { useCurrentActorOption } from "@/app/actor";
import { blockMessage, createPresentationResolver, type PresentationBlock } from "./presentation";
import { ResultRecorder } from "./ResultRecorder";
import { presentQueue } from "./presentQueue";
import { useConfirmedSlots } from "@/features/office-floor/data";
import { useNow } from "@/features/action-items/useNow";

const hhmm = (iso: string) => new Date(iso).toLocaleTimeString("ko-KR", { hour: "2-digit", minute: "2-digit", hour12: false });

/** 언제 쓰나 (2026-11-11): 책임자 검토를 통과해 감사 대기가 된 건을, 일정 시간에 감독관 앞에서 보여 줄 때 */
const STEPS = ["감사 대기 건 고르기 (일정 순)", "제시할 문서 선택", "PDF 열기 — 서버가 공개 승인 확인", "결과 기록 (Pass · Fail)"];

const shortRef = (ref: DocRef) => `${ref.version} · ${ref.sha256.slice(0, 8)}`;

export function PresentationPanel() {
  const sessionId = MOCK_SESSION.audit_session_id;
  const { data: items = [], isLoading } = useActionItems(sessionId);
  const [itemId, setItemId] = useState<string | null>(null);
  const [picked, setPicked] = useState<PdfEvidence | null>(null);
  const [block, setBlock] = useState<PresentationBlock | null>(null);
  const evidence = useEvidence(itemId);
  const { actor } = useCurrentActorOption(); // [MOCK] 상단 시연용 역할 전환 (실제 로그인 아님)
  const { data: slots = [] } = useConfirmedSlots(sessionId);
  const now = useNow();
  const queue = useMemo(() => presentQueue(items, slots, now), [items, slots, now]);

  // 상태는 증빙 API가 주는 값(서버 기준)을 씁니다. 목록 값은 표시용.
  const ready = evidence.data?.status === "AUDIT_READY";
  const submitted = (evidence.data?.selections ?? []).filter((s) => s.status === "SUBMITTED");
  const item = items.find((i) => i.id === itemId) ?? null;

  const scopeKey = JSON.stringify([sessionId, itemId, actor]);
  // [MOCK] MOCK 모드에는 Release Gate가 없으므로 resolver를 주지 않음 → 뷰어가 열기 버튼을 막고 안내를 보여줌
  const resolvePdf = useMemo(
    () => (USE_MOCK || !itemId || !ready ? null : createPresentationResolver({ auditSessionId: sessionId, actionItemId: itemId, actor }, setBlock)),
    [sessionId, itemId, ready, actor],
  );

  const chooseItem = (id: string) => {
    setItemId(id);
    setPicked(null);
    setBlock(null);
  };
  const chooseDoc = (document: DocRef, title: string) => {
    setPicked({ document, title });
    setBlock(null);
  };

  return (
    <div className="grid h-full min-h-0 grid-cols-[minmax(260px,0.8fr)_1.4fr] gap-4">
      <Card className="flex min-h-0 flex-col">
        <CardHeader title="제시할 증빙" extra={<Badge tone="front">외부 공개</Badge>} />
        <div className="flex-1 space-y-4 overflow-auto p-4">
          <ol className="grid grid-cols-4 gap-1.5 text-[11px]" aria-label="문서 제시 순서">
            {STEPS.map((t, n) => (
              <li key={t} className="rounded-md bg-front-soft px-2 py-1.5 text-front">
                <b className="mr-1">{n + 1}</b>
                {t}
              </li>
            ))}
          </ol>
          <p className="text-xs text-muted">
            감독관에게 보여주는 것은 외부 공개입니다. 감사 대기 건이라도 QA 공개 승인이 없는 문서는 열리지 않습니다. PDF를 열 때마다 서버가 다시 확인하고 제시 기록을 남깁니다.
          </p>
          {USE_MOCK && (
            <p className="rounded-lg border border-dashed border-amber p-3 text-xs text-amber">
              MOCK 모드: 공개 판정은 서버에서만 하므로 PDF를 열 수 없습니다. 실제 API 연결 후 사용하세요.
            </p>
          )}

          <section>
            <h3 className="mb-2 text-xs font-semibold text-muted">제시할 수 있는 건 (감사 대기 · 일정 순) {queue.ready.length}건</h3>
            {isLoading && <p className="text-sm text-muted">불러오는 중…</p>}
            {!isLoading && !queue.ready.length && (
              <p className="text-sm text-muted">감사 대기 건이 없습니다. Back Room에서 책임자 검토를 통과하면 여기에 나타납니다.</p>
            )}
            <ul className="space-y-1.5">
              {queue.ready.map(({ item: i, slot, next }) => (
                <li key={i.id}>
                  <button
                    type="button"
                    onClick={() => chooseItem(i.id)}
                    aria-pressed={i.id === itemId}
                    className={cn(
                      "flex w-full items-center gap-2 rounded-lg border px-3 py-2 text-left text-sm",
                      i.id === itemId ? "border-navy bg-navy-soft" : next ? "border-front" : "border-line hover:bg-canvas",
                    )}
                  >
                    <span className={cn("w-16 shrink-0 whitespace-nowrap font-mono text-xs", slot ? "text-ink" : "text-muted")}>{slot ? hhmm(slot.starts_at) : "일정 없음"}</span>
                    <span className="min-w-0 flex-1 truncate">
                      <b className="mr-1 font-mono text-xs">{i.display_no}</b>
                      {i.title}
                    </span>
                    {next && <Badge tone="front">다음</Badge>}
                  </button>
                </li>
              ))}
            </ul>
            {queue.notReady.length > 0 && (
              <details className="mt-2 text-xs text-muted">
                <summary className="cursor-pointer">아직 제시 불가 {queue.notReady.length}건 (감사 대기 전)</summary>
                <ul className="mt-1.5 space-y-1">
                  {queue.notReady.map((i) => (
                    <li key={i.id} className="flex items-center justify-between gap-2 rounded-md border border-dashed border-line px-2 py-1">
                      <span className="truncate">
                        <b className="mr-1 font-mono">{i.display_no}</b>
                        {i.title}
                      </span>
                      <ActionStatusBadge status={i.status} />
                    </li>
                  ))}
                </ul>
              </details>
            )}
          </section>

          {item && (
            <section>
              <h3 className="mb-2 text-xs font-semibold text-muted">제출된 증빙 — {item.title}</h3>
              {evidence.isLoading && <p className="text-sm text-muted">불러오는 중…</p>}
              {evidence.isError && <p role="alert" className="text-sm text-bad">증빙 상태를 불러오지 못했습니다.</p>}
              {evidence.data && !ready && (
                <p className="text-sm text-muted">감사 대기(AUDIT_READY)가 된 뒤에 제시할 수 있습니다. 지금 상태: {evidence.data.status}</p>
              )}
              {ready && !submitted.length && <p className="text-sm text-muted">제출된 증빙이 없습니다.</p>}
              {ready && (
                <ul className="space-y-1.5">
                  {submitted.map((s, n) => {
                    const title = s.title ?? `${item.title} 증빙 ${n + 1}`; // 제목이 없으면 순번으로 표시
                    const active = picked && sameDocRef(picked.document, s.document);
                    return (
                      <li key={`${s.document.document_id}:${s.document.sha256}`} className={cn("flex items-center justify-between gap-2 rounded-lg border px-3 py-2", active ? "border-navy bg-navy-soft" : "border-line")}>
                        <div className="min-w-0">
                          <div className="truncate text-sm">{title}</div>
                          <div className="font-mono text-[11px] text-muted">{shortRef(s.document)}</div>
                        </div>
                        <Button size="sm" variant={active ? "primary" : "outline"} onClick={() => chooseDoc(s.document, title)}>
                          제시할 문서로 선택
                        </Button>
                      </li>
                    );
                  })}
                </ul>
              )}
            </section>
          )}
          {item && ready && <ResultRecorder sessionId={sessionId} actionItemId={item.id} />}
        </div>
      </Card>

      <Card className="flex min-h-0 flex-col">
        <CardHeader title="문서 제시" />
        <div className="flex-1 space-y-3 overflow-auto p-4">
          {block && (
            <div role="alert" className="flex items-start gap-2 rounded-lg border border-bad/40 bg-bad-soft p-3 text-sm text-bad">
              <ShieldAlert className="mt-0.5 size-4 shrink-0" />
              <div>
                <div className="font-medium">{blockMessage(block)}</div>
                <div className="text-xs opacity-80">사유 코드: {block.reason}</div>
              </div>
            </div>
          )}
          {!picked && <p className="text-sm text-muted">왼쪽에서 제시할 증빙을 고르면 여기에 표시됩니다. 'PDF 열기'를 눌러야 서버에 요청합니다.</p>}
          {picked && <PdfEvidenceViewer evidence={picked} scopeKey={scopeKey} resolvePdf={resolvePdf} />}
        </div>
      </Card>
    </div>
  );
}
