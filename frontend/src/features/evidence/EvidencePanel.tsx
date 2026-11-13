// 증빙 · 검증 · QA 패널 (담당: 신예림). Back Room 틀(유수환)의 evidencePanel 슬롯에 들어갑니다.
// 판정은 모두 서버(Rule Engine·Context Checker·Release Gate)가 합니다. 이 화면은 결과를 보여 주기만 합니다.
import { useState } from "react";
import { useBackRoomContext } from "@/features/back-room-frame/BackRoomContext";
import { ApiError } from "@/shared/api/client";
import type { DocRef, ErrorTicketStatus } from "@/shared/contracts";
import { USE_MOCK } from "@/mocks";
import { Badge } from "@/shared/ui/badge";
import { Button } from "@/shared/ui/button";
import { cn } from "@/shared/lib/utils";
import { RejectReasonDialog } from "@/features/back-room/RejectReasonDialog";
import * as api from "./api";
import { useEvidence, useEvidenceMutation, useQaQueue, useTickets } from "./hooks";
import type { Finding, SubmissionResult, Ticket } from "./types";

const ERROR_LABEL: Record<string, string> = {
  DOC_MISSING: "증빙 누락",
  WRONG_VERSION: "버전·해시 오류",
  SCOPE_MISMATCH: "범위 불일치",
  UNAPPROVED: "사내 미승인",
  RESTRICTED: "공개 제한",
  POTENTIAL_GAP: "사람 확인 필요",
  OTHER: "사람이 지적",
};
const STAGE_LABEL: Record<string, string> = { ASSIGNEE: "담당자 문제 보고", REVIEWER: "책임자 반려" };

const TICKET_NEXT: Record<ErrorTicketStatus, ErrorTicketStatus[]> = {
  OPEN: ["ASSIGNED", "REJECTED"],
  ASSIGNED: ["FIX_IN_PROGRESS", "REJECTED"],
  FIX_IN_PROGRESS: ["RECHECK", "REJECTED"],
  RECHECK: ["FIX_IN_PROGRESS", "REJECTED"], // RESOLVED는 다시 제출해서 검증이 통과할 때 서버가 바꿈
  RESOLVED: [],
  REJECTED: [],
};
const TICKET_LABEL: Record<ErrorTicketStatus, string> = {
  OPEN: "접수", ASSIGNED: "부서 배정", FIX_IN_PROGRESS: "수정 중", RECHECK: "재검증 요청", RESOLVED: "해결", REJECTED: "종결(무효)",
}; // prettier-ignore

const short = (ref: DocRef) => `${ref.version} · ${ref.sha256.slice(0, 8)}…`;
const errorText = (e: unknown) => (e instanceof ApiError ? `${e.message}${e.code ? ` (${e.code})` : ""}` : e ? String(e) : null);

/** 공개 승인 409의 열린 BLOCKING 티켓 ID (contracts §3.2 조건 A). 해당 오류가 아니면 null */
export function openBlockingTicketIds(e: unknown): string[] | null {
  if (!(e instanceof ApiError) || e.details.reason !== "OPEN_BLOCKING_TICKETS") return null;
  const ids = e.details.error_ticket_ids;
  return Array.isArray(ids) ? ids.map(String) : [];
}

function ErrorLine({ error }: { error: unknown }) {
  const text = errorText(error);
  return text ? <p className="rounded-md bg-bad-soft px-2 py-1 text-xs text-bad">{text}</p> : null;
}

function MockNote({ children }: { children: React.ReactNode }) {
  return USE_MOCK ? <p className="text-[11px] text-amber">⚠️ MOCK — {children}</p> : null;
}

function FindingRow({ f }: { f: Finding }) {
  return (
    <li className={cn("rounded-md border px-2 py-1.5 text-xs", f.severity === "BLOCKING" ? "border-bad/30 bg-bad-soft" : "border-amber/30 bg-amber-soft")}>
      <div className="flex flex-wrap items-center gap-1">
        <Badge tone={f.severity === "BLOCKING" ? "bad" : "amber"}>{f.severity === "BLOCKING" ? "차단" : "경고"}</Badge>
        <span className="font-semibold">{ERROR_LABEL[f.error_code] ?? f.error_code}</span>
        <span className="text-muted">{f.rule_id}</span>
      </div>
      <p className="mt-1 break-words text-ink">{f.message}</p>
    </li>
  );
}

// ---------------------------------------------------------------- 증빙 탭

function EvidenceTab() {
  const ctx = useBackRoomContext();
  const id = ctx.action_item_id;
  const { data: status, error: loadError } = useEvidence(id);
  // 증빙 후보 = 검색 패널이 '후보로 보내기'로 넘긴 목록 (Back Room context, contracts §5-E). 점수는 표시·정렬 전용
  const candidates = [...ctx.candidates].sort((a, b) => b.relevance_score - a.relevance_score);
  const [result, setResult] = useState<SubmissionResult | null>(null);
  const select = useEvidenceMutation((ref: DocRef) => api.selectEvidence(id!, ref, ctx.actor));
  const exclude = useEvidenceMutation((v: { documentId: string; reason: string }) => api.excludeEvidence(id!, v.documentId, v.reason, ctx.actor));
  const submit = useEvidenceMutation(() => api.submitEvidence(id!, status!.row_version, ctx.actor));

  if (!id) return <p className="p-4 text-sm text-muted">왼쪽에서 Action Item을 고르세요.</p>;
  if (loadError) return <div className="p-4"><ErrorLine error={loadError} /></div>;
  if (!status) return <p className="p-4 text-sm text-muted">불러오는 중…</p>;

  const editable = status.status === "ASSIGNED" || status.status === "COLLECTING";
  const active = status.selections.filter((s) => s.status !== "EXCLUDED");
  const chosen = new Set(active.map((s) => s.document.document_id));
  const titleOf = (s: (typeof status.selections)[number]) =>
    s.title ?? candidates.find((c) => c.document.document_id === s.document.document_id)?.title ?? s.document.document_id.slice(0, 8);

  return (
    <div className="space-y-4 p-4">
      <div className="flex items-center justify-between text-xs">
        <span>
          상태 <Badge tone="navy">{status.status}</Badge>
        </span>
        {status.latest_validation && (
          <span className="text-muted">
            최근 검증 {status.latest_validation.passed ? "통과" : "실패"} · 본문 검사 {status.latest_validation.context_check_status ?? "-"}
          </span>
        )}
      </div>
      <MockNote>증빙·검증 결과는 브라우저 MOCK 서버가 냅니다 (문서별 판정은 실제 Rule Engine 결과를 옮긴 값).</MockNote>
      {!editable && <p className="rounded-md bg-canvas px-2 py-1.5 text-xs text-muted">증빙은 부서 배정(ASSIGNED) 후 수집 단계에서만 바꿀 수 있습니다.</p>}

      <section>
        <h3 className="mb-1 text-xs font-semibold text-muted">증빙 후보</h3>
        <p className="text-[11px] text-muted">검색 패널에서 보낸 후보입니다. 후보는 선택된 증빙이 아니며, "선택"해야 증빙으로 등록됩니다.</p>
        <ul className="mt-1 space-y-1">
          {candidates.map((c) => {
            const registered = chosen.has(c.document.document_id);
            return (
              <li key={c.document.document_id} className="flex items-center justify-between gap-2 rounded-md border border-line px-2 py-1.5 text-xs">
                <div className="min-w-0">
                  <div className="truncate font-medium">{c.title}</div>
                  <div className="text-muted">{short(c.document)} · 검색 점수 {c.relevance_score.toFixed(2)} (표시용)</div>
                </div>
                <span className="flex shrink-0 gap-1">
                  <Button size="sm" variant="outline" disabled={!editable || registered || select.isPending} onClick={() => select.mutate(c.document)}>
                    {registered ? "선택됨" : "선택"}
                  </Button>
                  {!registered && (
                    <Button size="sm" variant="ghost" onClick={() => ctx.removeCandidate(c.document)}>빼기</Button>
                  )}
                </span>
              </li>
            );
          })}
          {!candidates.length && <li className="text-xs text-muted">아직 받은 후보가 없습니다.</li>}
        </ul>
        <ErrorLine error={select.error} />
      </section>

      <section>
        <h3 className="mb-1 text-xs font-semibold text-muted">선택한 증빙</h3>
        <ul className="space-y-1">
          {status.selections.map((s) => (
            <li key={s.document.document_id} className="flex items-center justify-between gap-2 rounded-md border border-line px-2 py-1.5 text-xs">
              <div className="min-w-0">
                <div className={cn("truncate font-medium", s.status === "EXCLUDED" && "text-muted line-through")}>{titleOf(s)}</div>
                <div className="text-muted">
                  {s.status} · {short(s.document)}
                  {s.exclusion_reason && ` · 제외 사유: ${s.exclusion_reason}`}
                </div>
              </div>
              {s.status !== "EXCLUDED" && (
                <Button
                  size="sm" variant="ghost" disabled={!editable || exclude.isPending}
                  onClick={() => {
                    const reason = window.prompt("제외 사유를 입력하세요");
                    if (reason) exclude.mutate({ documentId: s.document.document_id, reason });
                  }}
                >
                  제외
                </Button>
              )}
            </li>
          ))}
          {!status.selections.length && <li className="text-xs text-muted">아직 고른 증빙이 없습니다.</li>}
        </ul>
        <ErrorLine error={exclude.error} />
      </section>

      <div className="flex items-center gap-2">
        <Button className="shrink-0 whitespace-nowrap" disabled={status.status !== "COLLECTING" || submit.isPending} onClick={() => submit.mutate(undefined, { onSuccess: setResult })}>
          제출하고 검증
        </Button>
        <span className="text-[11px] text-muted">판정은 서버의 Rule Engine·Context Checker가 합니다.</span>
      </div>
      <ErrorLine error={submit.error} />

      {result && result.validation.action_item_id === id && (
        <section className="space-y-1">
          <h3 className="text-xs font-semibold">
            검증 결과 — {result.validation.passed ? <span className="text-ok">통과</span> : <span className="text-bad">보완 필요</span>} → {result.action_item_status}
          </h3>
          <ul className="space-y-1">
            {result.validation.findings.map((f, i) => <FindingRow key={i} f={f} />)}
            {!result.validation.findings.length && <li className="text-xs text-ok">발견된 문제가 없습니다.</li>}
          </ul>
          {result.validation.passed && result.action_item_status === "COLLECTING" && (
            <p className="rounded-md bg-amber-soft px-2 py-1.5 text-[11px] text-amber">
              이번 검증은 통과했지만, 이전에 생긴 오류 티켓이 아직 "재검증 요청" 전이라 QA로 넘어가지 않았습니다. 오류 목록에서 수정 후 재검증 요청을 한 뒤 다시 제출하세요.
            </p>
          )}
          <p className="text-[11px] text-muted">규칙 버전 {result.validation.rule_set_version}</p>
        </section>
      )}
    </div>
  );
}

// ---------------------------------------------------------------- 오류 목록 탭

/** 담당자 '문제 보고'(사유 필수) → OTHER 티켓. 권한·상태·문서 ACL 판단은 서버가 합니다 (contracts §4.3) */
function ProblemReport() {
  const ctx = useBackRoomContext();
  const id = ctx.action_item_id;
  const { data: status } = useEvidence(id);
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState("");
  const [documentId, setDocumentId] = useState("");
  const report = useEvidenceMutation(() => api.reportProblem(id!, reason, ctx.actor, documentId || null));

  if (!id || !status) return null;
  const reportable = status.status === "ASSIGNED" || status.status === "COLLECTING";
  const docs = status.selections.filter((s) => s.status !== "EXCLUDED");
  const close = () => { setOpen(false); setReason(""); setDocumentId(""); report.reset(); }; // prettier-ignore

  return (
    <section className="rounded-md border border-line p-2 text-xs">
      {!open ? (
        <div className="flex items-center justify-between gap-2">
          <span className="text-muted">
            {reportable ? "검증 규칙으로 잡히지 않는 문제를 직접 남길 수 있습니다." : "문제 보고는 제출 전(ASSIGNED·COLLECTING)에만 할 수 있습니다."}
          </span>
          <Button size="sm" variant="outline" className="shrink-0 whitespace-nowrap" disabled={!reportable} onClick={() => setOpen(true)}>
            👤 문제 보고
          </Button>
        </div>
      ) : (
        <form
          className="space-y-1.5"
          onSubmit={(e) => {
            e.preventDefault();
            report.mutate(undefined, { onSuccess: close });
          }}
        >
          <label className="block font-semibold" htmlFor="problem-reason">문제 보고 — 사유 (필수)</label>
          <textarea
            id="problem-reason" rows={3} value={reason} onChange={(e) => setReason(e.target.value)}
            className="w-full rounded-md border border-line px-2 py-1" placeholder="예: 원자료 첨부가 빠져 있어 확인 필요"
          />
          <label className="flex items-center gap-1.5">
            <span className="shrink-0 text-muted">관련 문서 (선택)</span>
            <select value={documentId} onChange={(e) => setDocumentId(e.target.value)} className="min-w-0 flex-1 rounded-md border border-line px-1 py-0.5">
              <option value="">문서 지정 안 함</option>
              {docs.map((s) => <option key={s.document.document_id} value={s.document.document_id}>{s.title ?? s.document.document_id.slice(0, 8)} · {short(s.document)}</option>)}
            </select>
          </label>
          <p className="text-[11px] text-muted">그 건의 담당자만 보고할 수 있습니다. 화면 위 역할 전환에서 담당자로 바꿔 주세요. 보고한 문제는 막는 오류(BLOCKING)라, 고쳐서 "재검증 요청"으로 옮긴 뒤 다시 제출하면 해결됩니다.</p>
          <ErrorLine error={report.error} />
          <div className="flex justify-end gap-1">
            <Button size="sm" variant="ghost" type="button" onClick={close}>취소</Button>
            <Button size="sm" type="submit" disabled={!reason.trim() || report.isPending}>보고</Button>
          </div>
        </form>
      )}
    </section>
  );
}

function ErrorListTab({ focusIds = [], onClearFocus }: { focusIds?: string[]; onClearFocus?: () => void }) {
  const ctx = useBackRoomContext();
  const [openOnly, setOpenOnly] = useState(true);
  const { data, error } = useTickets(ctx.audit_session_id, openOnly);
  const focused = new Set(focusIds);
  const missing = data ? focusIds.filter((id) => !data.items.some((t) => t.id === id)).length : 0;
  const change = useEvidenceMutation((v: { t: Ticket; to: ErrorTicketStatus; reason?: string; dept?: string }) =>
    api.changeTicketStatus(v.t, v.to, ctx.actor, { reason: v.reason, assigned_department: v.dept }),
  );

  const move = (t: Ticket, to: ErrorTicketStatus) => {
    if (to === "REJECTED") {
      const reason = window.prompt("무효로 종결하는 사유를 입력하세요");
      if (reason) change.mutate({ t, to, reason });
    } else if (to === "ASSIGNED") {
      const dept = window.prompt("담당 부서 코드를 입력하세요 (예: VALIDATION, QA)", ctx.department_code ?? "");
      if (dept) change.mutate({ t, to, dept });
    } else change.mutate({ t, to });
  };

  return (
    <div className="space-y-2 p-4">
      <ProblemReport key={ctx.action_item_id ?? "none"} />
      <label className="flex items-center gap-1.5 text-xs text-muted">
        <input type="checkbox" checked={openOnly} onChange={(e) => setOpenOnly(e.target.checked)} /> 열린 티켓만
      </label>
      <ErrorLine error={error ?? change.error} />
      {focusIds.length > 0 && (
        <div className="flex items-center justify-between gap-2 rounded-md border border-bad/30 bg-bad-soft px-2 py-1.5 text-xs text-bad">
          <span>
            공개 승인을 막은 열린 BLOCKING 티켓 {focusIds.length}건을 강조했습니다.
            {missing > 0 && ` (${missing}건은 지금 목록에 없습니다 — 다른 Action Item이거나 이미 처리됐을 수 있어요)`}
          </span>
          <Button size="sm" variant="ghost" onClick={onClearFocus}>강조 해제</Button>
        </div>
      )}
      <ul className="space-y-1.5">
        {data?.items.map((t) => (
          <li
            key={t.id}
            ref={(el) => { if (el && focused.has(t.id) && t.id === focusIds[0]) el.scrollIntoView({ block: "nearest" }); }}
            className={cn("rounded-md border px-2 py-1.5 text-xs", focused.has(t.id) ? "border-bad ring-2 ring-bad/40" : "border-line")}
          >
            <div className="flex flex-wrap items-center gap-1">
              <Badge tone={t.severity === "BLOCKING" ? "bad" : "amber"}>{ERROR_LABEL[t.error_code] ?? t.error_code}</Badge>
              {t.error_code !== "OTHER" && <span className="text-muted">{t.rule_id}</span>}
              <Badge tone="navy">{TICKET_LABEL[t.status]}</Badge>
              {t.assigned_department && <span className="text-muted">담당 {t.assigned_department}</span>}
              {t.created_stage && <span className="text-muted">{STAGE_LABEL[t.created_stage] ?? t.created_stage} · {t.created_by}</span>}
            </div>
            <p className="mt-1 break-words">{t.ticket_reason ?? t.message}</p>
            <div className="mt-1 flex flex-wrap gap-1">
              {TICKET_NEXT[t.status].map((to) => (
                <Button key={to} size="sm" variant={to === "REJECTED" ? "ghost" : "outline"} disabled={change.isPending} onClick={() => move(t, to)}>
                  {TICKET_LABEL[to]}
                </Button>
              ))}
            </div>
          </li>
        ))}
        {data && !data.items.length && <li className="text-xs text-muted">티켓이 없습니다.</li>}
      </ul>
      <p className="text-[11px] text-muted">
        "해결"은 재검증 요청 뒤 다시 제출해서 오류가 사라지면 서버가 바꿉니다. 사람이 지적한 티켓은 재검증으로 닫히지 않고, 담당자 보고는 다시 제출할 때, 책임자 반려는 책임자가 승인할 때 해결됩니다.
      </p>
    </div>
  );
}

// ---------------------------------------------------------------- QA 검토 탭

function QaReviewTab({ onShowTickets }: { onShowTickets: (ticketIds: string[]) => void }) {
  const ctx = useBackRoomContext();
  const { data, error } = useQaQueue(ctx.audit_session_id);
  const decide = useEvidenceMutation((v: { id: string; decision: "APPROVE" | "REJECT"; reason?: string }) =>
    api.qaDecision(v.id, v.decision, ctx.actor, v.reason),
  );
  const approve = useEvidenceMutation((ref: DocRef) => api.approveRelease(ctx.audit_session_id, ref, ctx.actor));
  const revoke = useEvidenceMutation((v: { approvalId: string; reason: string }) => api.revokeRelease(v.approvalId, v.reason, ctx.actor));
  const blockedBy = openBlockingTicketIds(approve.error); // 조건 A: 409 OPEN_BLOCKING_TICKETS → 티켓 바로가기 (유수환, 2026-11-11)
  const [rejecting, setRejecting] = useState<{ id: string; title: string } | null>(null); // 반려 사유 창 (유수환, 2026-11-13)

  return (
    <div className="space-y-2 p-4">
      <p className="rounded-md bg-canvas px-2 py-1.5 text-[11px] text-muted">
        책임자 검토 승인(대응 준비 완료)과 외부 공개 승인은 다릅니다. 외부로 나가는 문서는 문서 버전마다 공개 승인을 따로 받고, 다운로드 때 Release Gate가 다시 확인합니다.
      </p>
      <p className="rounded-md bg-canvas px-2 py-1.5 text-[11px] text-muted">
        검토 승인·반려는 그 건의 책임자로, 공개 승인·무효화는 QA로 화면 위 역할 전환에서 바꿔 주세요. 다른 역할로 누르면 서버가 거절합니다.
      </p>
      <ErrorLine error={error ?? decide.error ?? (blockedBy ? null : approve.error) ?? revoke.error} />
      {blockedBy && (
        <div className="space-y-1 rounded-md border border-bad/30 bg-bad-soft px-2 py-1.5 text-xs text-bad">
          <p>
            <span className="font-semibold">공개 승인 불가</span>
            {approve.variables && <span className="text-muted"> · {short(approve.variables)}</span>}
          </p>
          <p>이 문서에 열린 BLOCKING 오류 티켓 {blockedBy.length}건이 있습니다. 티켓을 해결한 뒤 다시 공개 승인하세요.</p>
          <Button size="sm" variant="outline" onClick={() => onShowTickets(blockedBy)}>열린 티켓 {blockedBy.length}건 보기</Button>
        </div>
      )}
      <ul className="space-y-2">
        {data?.items.map((q) => (
          <li key={q.action_item_id} className="rounded-md border border-line p-2 text-xs">
            <div className="flex items-center justify-between gap-2">
              <span className="font-semibold">{q.title}</span>
              <div className="flex gap-1">
                <Button size="sm" disabled={decide.isPending} onClick={() => decide.mutate({ id: q.action_item_id, decision: "APPROVE" })}>QA 승인</Button>
                <Button
                  size="sm" variant="outline" disabled={decide.isPending}
                  onClick={() => setRejecting({ id: q.action_item_id, title: q.title })}
                >
                  반려
                </Button>
              </div>
            </div>
            {q.warnings.map((w) => (
              <p key={w.id} className="mt-1 rounded bg-amber-soft px-1.5 py-1 text-amber">확인 필요: {w.message}</p>
            ))}
            <ul className="mt-1 space-y-1">
              {q.submitted.map((ref) => {
                const st = q.release_status[ref.document_id] ?? "NONE";
                const approvalId = q.active_approval_ids[ref.document_id];
                return (
                  <li key={ref.document_id} className="flex items-center justify-between gap-2">
                    <span className="text-muted">{short(ref)}</span>
                    <span className="flex items-center gap-1">
                      <Badge tone={st === "ACTIVE" ? "ok" : st === "REVOKED" ? "bad" : "neutral"}>
                        {st === "ACTIVE" ? "공개 승인" : st === "REVOKED" ? "승인 무효화됨" : "공개 승인 전"}
                      </Badge>
                      {approvalId ? (
                        <Button
                          size="sm" variant="ghost" disabled={revoke.isPending}
                          onClick={() => {
                            const reason = window.prompt("무효화 사유를 입력하세요");
                            if (reason) revoke.mutate({ approvalId, reason });
                          }}
                        >
                          무효화
                        </Button>
                      ) : (
                        <Button size="sm" variant="outline" disabled={approve.isPending} onClick={() => approve.mutate(ref)}>공개 승인</Button>
                      )}
                    </span>
                  </li>
                );
              })}
            </ul>
          </li>
        ))}
        {data && !data.items.length && <li className="text-xs text-muted">QA 검토 대기 중인 항목이 없습니다.</li>}
      </ul>
      {rejecting && (
        <RejectReasonDialog
          title={rejecting.title}
          onClose={() => setRejecting(null)}
          onConfirm={(reason) => {
            decide.mutate({ id: rejecting.id, decision: "REJECT", reason });
            setRejecting(null);
          }}
        />
      )}
    </div>
  );
}

// ---------------------------------------------------------------- 패널

const TABS = [
  { id: "evidence", label: "증빙" },
  { id: "errors", label: "오류 목록" },
  { id: "qa", label: "QA 검토" },
] as const;

export function EvidencePanel() {
  const ctx = useBackRoomContext();
  const [tab, setTab] = useState<(typeof TABS)[number]["id"]>("evidence");
  const [focusIds, setFocusIds] = useState<string[]>([]); // QA 검토 탭의 "열린 티켓 보기"로 넘어온 티켓
  const showTickets = (ids: string[]) => {
    setFocusIds(ids);
    setTab("errors");
  };
  return (
    <div className="flex h-full flex-col">
      <div className="flex gap-1 border-b border-line px-3 pt-2">
        {TABS.map((t) => (
          <button
            key={t.id}
            onClick={() => {
              setFocusIds([]);
              setTab(t.id);
            }}
            className={cn("rounded-t-md px-3 py-1.5 text-xs font-medium", tab === t.id ? "bg-navy-soft text-navy" : "text-muted hover:bg-canvas")}
          >
            {t.label}
          </button>
        ))}
      </div>
      <div className="min-h-0 flex-1 overflow-auto">
        {/* Action Item을 바꾸면 화면 상태(검증 결과 등)를 초기화 (contracts §5-E 후보 규칙 ④) */}
        {tab === "evidence" && <EvidenceTab key={ctx.action_item_id ?? "none"} />}
        {tab === "errors" && <ErrorListTab focusIds={focusIds} onClearFocus={() => setFocusIds([])} />}
        {tab === "qa" && <QaReviewTab onShowTickets={showTickets} />}
      </div>
    </div>
  );
}
