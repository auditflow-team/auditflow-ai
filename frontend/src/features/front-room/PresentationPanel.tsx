// Front Room 문서 제시 탭 (담당: 유수환). contracts §5-G
// 쓰는 때: QA 승인까지 마친 감사 대기 건을 감독관에게 보여 줄 때 (2026-11-14, ADR-020).
// 2026-11-11 개편: 위에 필터(감사관 · 담당자 · Action Item 검색) → 감사 대기 건 표(번호 · 담당자 · Action Item · 문서 아이콘)
//   - 문서 아이콘 한 번 클릭: 오른쪽 '문서 제시'에 그 건의 제출 문서 미리보기
//   - 두 번 클릭: 그 건의 제출 문서를 내려받기
// 미리보기·내려받기 모두 서버 '문서 제시' API를 거칩니다 — 요청마다 Release Gate 판정(ADR-020: QA 공개 승인 ACTIVE까지 확인,
//   공개 등급·버전·해시도 확인. ADR-015의 '공개 승인 없이 제시'는 대체됨), 제시 기록이 남습니다.
// 2026-11-13 화면 피드백: 왼쪽 목록을 좁히고 PDF를 크게, PDF 왼쪽 썸네일 칸은 처음에 접어 둠(브라우저 PDF 뷰어 ☰로 다시 열림).
// 화면은 공개 여부를 판정하지 않고 결과(PDF 또는 막힌 이유)만 보여 줍니다.
import { useEffect, useMemo, useRef, useState } from "react";
import { FileText, ShieldAlert } from "lucide-react";
import { Card, CardHeader } from "@/shared/ui/card";
import { Badge } from "@/shared/ui/badge";
import { cn } from "@/shared/lib/utils";
import type { DocRef } from "@/shared/contracts";
import { MOCK_SESSION, USE_MOCK } from "@/mocks";
import { useActionItems } from "@/features/action-items/hooks";
import { personName, usePeople } from "@/features/action-items/people";
import { getEvidence } from "@/features/evidence/api";
import { useEvidence } from "@/features/evidence/hooks";
import { sameDocRef } from "@/features/back-room-frame/BackRoomContext";
import { useConfirmedSlots } from "@/features/office-floor/data";
import { useNow } from "@/features/action-items/useNow";
import { useCurrentActorOption } from "@/app/actor";
import { blockMessage, isWaitingBlock, createPresentationResolver, type PresentationBlock } from "./presentation";
import { ResultRecorder } from "./ResultRecorder";
import { latestByItem, outcomeOf, useFrontRoomResults } from "./results";
import { EMPTY_PRESENT_FILTERS, auditorOfItem, downloadName, filterPresent, presentQueue, type PresentFilters } from "./presentQueue";

const CLICK_DELAY_MS = 250; // 두 번 클릭과 구분하려고 한 번 클릭은 잠깐 기다렸다 처리
const selectCls = "h-8 rounded-md border border-line bg-surface px-2 text-sm";
/** 브라우저 PDF 뷰어 열기 옵션: 썸네일 칸 접기, 폭 맞춤 (지원하지 않는 뷰어는 무시) */
export const pdfViewerUrl = (url: string) => (url.includes("#") ? url : `${url}#navpanes=0&view=FitH`);

interface Preview {
  document: DocRef;
  title: string;
  url: string | null; // blob URL (허용됐을 때)
  loading: boolean;
}

export function PresentationPanel() {
  const sessionId = MOCK_SESSION.audit_session_id;
  const { data: items = [], isLoading } = useActionItems(sessionId);
  const { data: slots = [] } = useConfirmedSlots(sessionId);
  const { data: people = [] } = usePeople();
  const { actor } = useCurrentActorOption(); // [MOCK] 사이드바 시연용 역할 전환 (실제 로그인 아님)
  const now = useNow();
  const [filters, setFilters] = useState<PresentFilters>(EMPTY_PRESENT_FILTERS);
  const [itemId, setItemId] = useState<string | null>(null);
  const [block, setBlock] = useState<PresentationBlock | null>(null);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [downloading, setDownloading] = useState<string | null>(null);
  const [pick, setPick] = useState(0); // 같은 건을 다시 눌러도 미리보기를 다시 열도록
  const clickTimer = useRef<number | null>(null);
  const abort = useRef<AbortController | null>(null);

  const { data: results = [] } = useFrontRoomResults(sessionId);
  // 2026-11-14 피드백: 감사 완료·Pass·Fail이 기록된 건은 Post-Audit로 넘어감 — 지금 고른 건만 남겨 두고,
  // 다른 건을 고르거나 화면을 나가면(선택 초기화) 목록에서 빠집니다.
  const recorded = useMemo(() => {
    const ids = new Set<string>();
    for (const [id, r] of latestByItem(results)) if (outcomeOf(r)) ids.add(id);
    return ids;
  }, [results]);
  const ready = useMemo(
    () => presentQueue(items, slots, now).ready.filter((r) => !recorded.has(r.item.id) || r.item.id === itemId),
    [items, slots, now, recorded, itemId],
  ); // 감사 대기 건만 (결과 기록 전)
  const rows = filterPresent(ready, filters);
  const auditors = [...new Set(ready.map((r) => auditorOfItem(r.item)).filter((c): c is string => !!c))].sort();
  const assignees = [...new Set(ready.map((r) => r.item.assignee_id).filter((a): a is string => !!a))];
  const item = items.find((i) => i.id === itemId) ?? null;
  const evidence = useEvidence(itemId);
  const submitted = (evidence.data?.selections ?? []).filter((s) => s.status === "SUBMITTED");

  // blob URL은 바뀌거나 화면을 떠날 때 해제
  useEffect(() => () => void (preview?.url && URL.revokeObjectURL(preview.url)), [preview?.url]);
  useEffect(() => () => abort.current?.abort(), []);

  const resolverFor = (id: string) => (USE_MOCK ? null : createPresentationResolver({ auditSessionId: sessionId, actionItemId: id, actor }, setBlock));

  async function show(id: string, document: DocRef, title: string) {
    abort.current?.abort();
    const resolve = resolverFor(id);
    setPreview({ document, title, url: null, loading: !!resolve });
    if (!resolve) return;
    const controller = new AbortController();
    abort.current = controller;
    try {
      const res = await resolve(document, controller.signal);
      if (controller.signal.aborted) return;
      const url = res.status === "allowed" ? (res.source.kind === "blob" ? URL.createObjectURL(res.source.blob) : res.source.url) : null;
      setPreview({ document, title, url, loading: false });
    } catch (e) {
      if ((e as Error)?.name !== "AbortError") setPreview({ document, title, url: null, loading: false });
    }
  }

  /** 한 번 클릭: 그 건을 고르고 첫 문서를 미리보기 */
  function onIconClick(id: string) {
    if (clickTimer.current) window.clearTimeout(clickTimer.current);
    clickTimer.current = window.setTimeout(() => {
      clickTimer.current = null;
      setItemId(id);
      setBlock(null);
      setPreview(null);
      setPick((n) => n + 1);
    }, CLICK_DELAY_MS);
  }

  /** 두 번 클릭: 그 건의 제출 문서를 모두 내려받기 (문서마다 서버가 공개 승인 확인) */
  async function onIconDoubleClick(id: string) {
    if (clickTimer.current) window.clearTimeout(clickTimer.current);
    clickTimer.current = null;
    setItemId(id);
    const resolve = resolverFor(id);
    if (!resolve) {
      setBlock({ status: 0, reason: "MOCK_MODE" });
      return;
    }
    const target = items.find((i) => i.id === id);
    setDownloading(id);
    try {
      const ev = await getEvidence(id);
      for (const s of ev.selections.filter((x) => x.status === "SUBMITTED")) {
        const res = await resolve(s.document, new AbortController().signal);
        if (res.status !== "allowed") continue; // 막힌 이유는 setBlock으로 표시됨
        const href = res.source.kind === "blob" ? URL.createObjectURL(res.source.blob) : res.source.url;
        const a = window.document.createElement("a");
        a.href = href;
        a.download = downloadName(target?.display_no ?? null, s.title ?? s.document.document_id, s.document.version);
        a.click();
        if (res.source.kind === "blob") window.setTimeout(() => URL.revokeObjectURL(href), 1000);
      }
    } finally {
      setDownloading(null);
    }
  }

  // 건을 고르면 첫 제출 문서를 자동으로 미리보기 (한 번 클릭의 결과)
  const firstDoc = submitted[0];
  useEffect(() => {
    if (itemId && firstDoc && !preview) void show(itemId, firstDoc.document, firstDoc.title ?? "제출 문서 1");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [itemId, firstDoc?.document.document_id, pick]);

  const set = (patch: Partial<PresentFilters>) => setFilters((f) => ({ ...f, ...patch }));

  return (
    <div className="grid h-full min-h-0 grid-cols-[minmax(300px,0.6fr)_2fr] gap-4">
      <Card className="flex min-h-0 flex-col">
        <CardHeader title="제시한 증빙" extra={<Badge tone="front">외부 공개</Badge>} />
        <div className="flex flex-wrap items-center gap-2 border-b border-line px-4 py-2">
          <select aria-label="감사관" className={selectCls} value={filters.auditor ?? ""} onChange={(e) => set({ auditor: e.target.value || null })}>
            <option value="">감사관: 전체</option>
            {auditors.map((a) => (
              <option key={a} value={a}>
                감사관 {a}
              </option>
            ))}
          </select>
          <select aria-label="담당자" className={selectCls} value={filters.assignee ?? ""} onChange={(e) => set({ assignee: e.target.value || null })}>
            <option value="">담당자: 전체</option>
            {assignees.map((a) => (
              <option key={a} value={a}>
                {personName(people, a)}
              </option>
            ))}
          </select>
          <input
            aria-label="Action Item 검색"
            value={filters.q}
            onChange={(e) => set({ q: e.target.value })}
            placeholder="Action Item 검색 (번호·제목)"
            className="h-8 min-w-0 basis-full rounded-md border border-line bg-surface px-2 text-sm outline-none focus:border-navy"
          />
        </div>
        <p className="px-4 pt-2 text-[11px] text-muted">
          📄 한 번 클릭: 미리보기 · 두 번 클릭: 내려받기 — 서버가 확인하고 제시 기록을 남깁니다
        </p>
        <div className="min-h-0 flex-1 overflow-auto px-4 pb-4 pt-2">
          {isLoading ? (
            <p className="text-sm text-muted">불러오는 중…</p>
          ) : (
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-line text-left text-xs text-muted">
                  <th className="w-14 py-2 font-medium">번호</th>
                  <th className="w-16 py-2 pr-2 font-medium">담당자</th>
                  <th className="py-2 font-medium">Action Item</th>
                  <th className="w-12 py-2 text-center font-medium">문서</th>
                </tr>
              </thead>
              <tbody>
                {rows.map(({ item: i }) => (
                  <tr key={i.id} className={cn("border-b border-line", i.id === itemId && "bg-navy-soft")}>
                    <td className="py-2 font-mono text-xs font-semibold">{i.display_no}</td>
                    <td className="whitespace-nowrap py-2 pr-2">{personName(people, i.assignee_id) ?? "—"}</td>
                    <td className="truncate py-2">{i.title}</td>
                    <td className="py-1 text-center">
                      <button
                        type="button"
                        aria-label={`${i.display_no ?? i.title} 문서 — 한 번 클릭 미리보기, 두 번 클릭 내려받기`}
                        title="한 번 클릭: 미리보기 · 두 번 클릭: 내려받기"
                        onClick={() => onIconClick(i.id)}
                        onDoubleClick={() => void onIconDoubleClick(i.id)}
                        className="rounded-md p-1.5 text-navy hover:bg-navy-soft"
                      >
                        <FileText className={cn("size-5", downloading === i.id && "animate-pulse")} />
                      </button>
                    </td>
                  </tr>
                ))}
                {!rows.length && (
                  <tr>
                    <td colSpan={4} className="py-6 text-center text-sm text-muted">
                      {ready.length ? "조건에 맞는 건이 없습니다." : "감사 대기 건이 없습니다. Back Room에서 책임자 검토를 통과하면 여기에 나타납니다."}
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          )}
        </div>
      </Card>

      <Card className="flex min-h-0 flex-col">
        <CardHeader title={item ? `문서 제시 — ${item.display_no ?? ""} ${item.title}` : "문서 제시"} />
        <div className="flex min-h-0 flex-1 flex-col gap-3 overflow-auto p-4">
          {block && (
            <div
              role={isWaitingBlock(block) ? "status" : "alert"}
              className={cn(
                "flex items-start gap-2 rounded-lg border p-3 text-sm",
                isWaitingBlock(block) ? "border-amber/40 bg-amber-soft text-amber" : "border-bad/40 bg-bad-soft text-bad",
              )}
            >
              <ShieldAlert className="mt-0.5 size-4 shrink-0" />
              <div>
                <div className="font-medium">{block.reason === "MOCK_MODE" ? "MOCK 모드에서는 공개 판정을 할 수 없어 내려받을 수 없습니다 (?api=real)." : blockMessage(block)}</div>
                {block.reason !== "MOCK_MODE" && <div className="text-xs opacity-80">사유 코드: {block.reason}</div>}
              </div>
            </div>
          )}
          {!item && <p className="text-sm text-muted">왼쪽 표에서 📄 문서 아이콘을 누르면 그 건의 제출 문서를 여기서 미리 봅니다.</p>}
          {item && (
            <>
              {evidence.isLoading && <p className="text-sm text-muted">불러오는 중…</p>}
              {evidence.isError && <p role="alert" className="text-sm text-bad">제출 문서를 불러오지 못했습니다.</p>}
              {evidence.data && !submitted.length && <p className="text-sm text-muted">제출된 증빙이 없습니다.</p>}
              {submitted.length > 0 && (
                <div className="flex flex-wrap gap-1.5" role="tablist" aria-label="제출 문서">
                  {submitted.map((s, n) => {
                    const title = s.title ?? `제출 문서 ${n + 1}`;
                    const active = preview && sameDocRef(preview.document, s.document);
                    return (
                      <button
                        key={`${s.document.document_id}:${s.document.sha256}`}
                        type="button"
                        role="tab"
                        aria-selected={!!active}
                        onClick={() => void show(item.id, s.document, title)}
                        className={cn("rounded-md border px-2.5 py-1 text-xs", active ? "border-navy bg-navy text-white" : "border-line hover:bg-canvas")}
                      >
                        {title} <span className="font-mono opacity-70">{s.document.version}</span>
                      </button>
                    );
                  })}
                </div>
              )}
              {preview && (
                <div className="min-h-[480px] flex-1 overflow-hidden rounded-lg border border-line bg-canvas">
                  {USE_MOCK ? (
                    <p className="p-4 text-sm text-amber">MOCK 모드: 공개 판정은 서버에서만 하므로 PDF를 미리 볼 수 없습니다. `?api=real`에서 사용하세요.</p>
                  ) : preview.loading ? (
                    <p className="p-4 text-sm text-muted">서버가 확인하는 중…</p>
                  ) : preview.url ? (
                    <iframe title={`${preview.title} 미리보기`} src={pdfViewerUrl(preview.url)} className="h-full min-h-[480px] w-full" />
                  ) : (
                    <p className={cn("p-4 text-sm", block && isWaitingBlock(block) ? "text-amber" : "text-bad")}>
                      {block && isWaitingBlock(block) ? "공개 승인 후 열립니다." : "이 문서는 열 수 없습니다. 위 안내를 확인하세요."}
                    </p>
                  )}
                </div>
              )}
              <ResultRecorder sessionId={sessionId} actionItemId={item.id} />
            </>
          )}
        </div>
      </Card>
    </div>
  );
}
