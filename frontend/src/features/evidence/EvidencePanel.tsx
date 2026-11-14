// 증빙 · 검증 · QA 패널 (담당: 신예림, 2026-11-13 단계별 화면은 유수환 — 팀 확인). Back Room 틀(유수환)의 evidencePanel 슬롯에 들어갑니다.
// 판정은 모두 서버(Rule Engine·Context Checker·Release Gate)가 합니다. 이 화면은 결과를 보여 주기만 합니다.
import { useMemo, useRef, useState } from "react";
import { Send } from "lucide-react";
import { useBackRoomContext } from "@/features/back-room-frame/BackRoomContext";
import { ApiError } from "@/shared/api/client";
import type { DocRef, ErrorTicketStatus } from "@/shared/contracts";
import { USE_MOCK } from "@/mocks";
import { Badge } from "@/shared/ui/badge";
import { Button } from "@/shared/ui/button";
import { cn } from "@/shared/lib/utils";
import { RejectReasonDialog } from "@/features/back-room/RejectReasonDialog";
import { InlinePdf } from "@/features/pdf-viewer/InlinePdf";
import { createInternalPdfResolver } from "@/features/pdf-viewer/internalPdfApi";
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
const STAGE_LABEL: Record<string, string> = { ASSIGNEE: "담당자 문제 보고", REVIEWER: "책임자 반려", QA: "QA Fail" };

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

/** Back Room 작업 창 화면 (2026-11-13, 2026-11-14 개편). 없으면 예전 3탭 패널 (검색 패널 연동 테스트·live 확인용)
 *  evidence 증빙(제출한 증빙 · PDF 올리기 · Error Item으로 이관) / review 검토(책임자 확인) / qa QA 검토 / error Error Item 보완 */
export type EvidenceView = "evidence" | "review" | "qa" | "error";

export function EvidencePanel({ view, onGoToError }: { view?: EvidenceView; onGoToError?: (ticketId: string) => void } = {}) {
  return view ? <StagePanel view={view} onGoToError={onGoToError} /> : <TabbedEvidencePanel />;
}

function TabbedEvidencePanel() {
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

// ---------------------------------------------------------------- 단계별 화면 (2026-11-13 화면 피드백, 2026-11-14 개편 — 유수환)
// 고른 건 하나만 보여 줍니다. 규칙 검증(Rule Engine)은 서버에서 그대로 돌고, 화면에는 결과 상세를 내지 않습니다.
// 2026-11-14: Action Item → [증빙][검토], Error Item → [Error]만, QA Review → [QA 검토]만 (탭 구성은 Back Room 작업 창이 정함)
//   증빙: 제출한 증빙(제출) · PDF 올리기 · Error Item으로 이관(사유 필수)
//   검토: 담당자가 제출한 문서 + PDF 보기 → 제출(책임자 승인) / Error Item으로 이관(반려, 사유 필수) → QA 검토
//   QA 검토: 같은 구조 → 제출(QA 승인 → 일정 수립 중) / Error Item으로 이관(QA Fail, 사유 필수)
//   Error: PDF 올리기(맨 위, Action Item과 같은 양식) · 오류 이력(관련 문서 PDF 포함). 제출한 증빙 칸은 오류 이력과 겹쳐 뺌 (2026-11-14)

function StagePanel({ view, onGoToError }: { view: EvidenceView; onGoToError?: (ticketId: string) => void }) {
  const ctx = useBackRoomContext();
  const { data: status } = useEvidence(ctx.action_item_id);
  const editable = status?.status === "ASSIGNED" || status?.status === "COLLECTING";
  return (
    <div className="space-y-4 p-3">
      {view === "evidence" && (
        <>
          <SubmittedEvidence editable={editable} />
          {editable && <UploadPdf />}
          <ErrorRegister onRegistered={onGoToError} />
        </>
      )}
      {view === "review" &&
        (status?.status === "QA_REVIEW" ? (
          <ReviewDecision />
        ) : (
          status && <p className="rounded-lg bg-canvas px-2.5 py-2 text-xs text-muted">담당자가 증빙을 제출하면 여기에서 책임자가 확인합니다.</p>
        ))}
      {view === "qa" &&
        (status?.status === "AUDIT_READY" ? (
          <QaCheck onGoToError={onGoToError} />
        ) : (
          status && <p className="rounded-lg bg-canvas px-2.5 py-2 text-xs text-muted">책임자 확인을 마친 건이 여기로 옵니다.</p>
        ))}
      {view === "error" && (
        <>
          <UploadPdf fixing disabled={!editable} />
          <ErrorHistory />
        </>
      )}
    </div>
  );
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="space-y-1.5">
      <h3 className="text-xs font-bold text-muted">{title}</h3>
      {children}
    </section>
  );
}

const SELECTION_LABEL: Record<string, string> = { SELECTED: "제출 전", SUBMITTED: "제출됨" };

/** 내부 열람용 PDF 열기 (최윤지 InlinePdf · createInternalPdfResolver 호출만). MOCK이면 resolver 없음 */
function usePdfResolver() {
  const ctx = useBackRoomContext();
  const { actor_id, role, department_code } = ctx.actor;
  const id = ctx.action_item_id;
  return useMemo(() => (USE_MOCK ? null : createInternalPdfResolver(id, { actor_id, role, department_code })), [id, actor_id, role, department_code]);
}

/** 문서 목록 + 문서마다 [PDF 열기] — 검토·QA 검토·Error 화면 공통 */
function DocPdfList({ docs }: { docs: { ref: DocRef; title: string }[] }) {
  const resolvePdf = usePdfResolver();
  const [openDoc, setOpenDoc] = useState<string | null>(null);
  return (
    <ul className="space-y-1">
      {docs.map(({ ref, title }) => (
        <li key={ref.document_id} className="rounded-lg border-2 border-line px-2.5 py-1.5 text-xs">
          <div className="flex items-center justify-between gap-2">
            <span className="min-w-0">
              <span className="block truncate font-semibold">{title}</span>
              <span className="text-muted">{ref.version}</span>
            </span>
            <Button size="sm" variant="outline" aria-expanded={openDoc === ref.document_id} onClick={() => setOpenDoc(openDoc === ref.document_id ? null : ref.document_id)}>
              {openDoc === ref.document_id ? "PDF 닫기" : "PDF 열기"}
            </Button>
          </div>
          {openDoc === ref.document_id && <div className="mt-2"><InlinePdf document={ref} page={1} resolvePdf={resolvePdf} /></div>}
        </li>
      ))}
      {!docs.length && <li className="text-xs text-muted">제출한 문서가 없습니다.</li>}
    </ul>
  );
}

function SubmittedEvidence({ editable }: { editable: boolean }) {
  const ctx = useBackRoomContext();
  const id = ctx.action_item_id;
  const { data: status, error } = useEvidence(id);
  const exclude = useEvidenceMutation((v: { documentId: string; reason: string }) => api.excludeEvidence(id!, v.documentId, v.reason, ctx.actor));
  if (!id || !status) return error ? <ErrorLine error={error} /> : null;

  const open = editable && (status.status === "ASSIGNED" || status.status === "COLLECTING");
  const docs = status.selections.filter((s) => s.status !== "EXCLUDED");
  if (!docs.length) return <ErrorLine error={exclude.error} />; // 2026-11-14: 고른 문서가 없으면 칸·안내 문구 없이
  return (
    <Section title="제출한 증빙">
      <ul className="space-y-1">
        {docs.map((s) => (
          <li key={s.document.document_id} className="flex items-center justify-between gap-2 rounded-lg border-2 border-line px-2.5 py-1.5 text-xs">
            <div className="min-w-0">
              <div className="truncate font-semibold">{s.title ?? s.document.document_id.slice(0, 8)}</div>
              <div className="text-muted">{s.document.version} · {SELECTION_LABEL[s.status] ?? s.status}</div>
            </div>
            {open && (
              <Button
                size="sm" variant="ghost" disabled={exclude.isPending}
                onClick={() => {
                  const reason = window.prompt("이 문서를 빼는 사유를 입력하세요");
                  if (reason) exclude.mutate({ documentId: s.document.document_id, reason });
                }}
              >
                빼기
              </Button>
            )}
          </li>
        ))}
      </ul>
      <ErrorLine error={exclude.error} />
    </Section>
  );
}

/** Error Item으로 이관 (담당자 문제 보고 API). 사유는 7가지 중 하나 필수 (반려와 같음). 이관하면 Back Room Error Item 목록의 그 티켓으로 이동.
 *  서버가 그 건의 부서로 바로 배정해 '수정 중'이 됨 (2026-11-13) — 부서 배정을 누르지 않음 */
function ErrorRegister({ onRegistered }: { onRegistered?: (ticketId: string) => void }) {
  const ctx = useBackRoomContext();
  const id = ctx.action_item_id;
  const { data: status } = useEvidence(id);
  const [open, setOpen] = useState(false);
  const report = useEvidenceMutation((reason: string) => api.reportProblem(id!, reason, ctx.actor, null));
  if (!id || !status || !(status.status === "ASSIGNED" || status.status === "COLLECTING")) return null;

  return (
    <Section title="Error Item으로 이관">
      <div className="flex items-center justify-between gap-2 text-xs">
        <span className="text-muted">Top 5에 맞는 문서가 없거나 다른 문제가 있으면 사유를 골라 이관하세요.</span>
        <Button size="sm" variant="outline" className="shrink-0" disabled={report.isPending} onClick={() => setOpen(true)}>Error Item으로 이관</Button>
      </div>
      <ErrorLine error={report.error} />
      {open && (
        <RejectReasonDialog
          title="그 건의 담당자만 이관할 수 있습니다. 사유를 하나 골라야 합니다."
          heading="Error Item 이관 사유"
          confirmLabel="이관"
          onClose={() => setOpen(false)}
          onConfirm={(reason) => {
            setOpen(false);
            report.mutate(reason, { onSuccess: (t) => onRegistered?.(t.id) });
          }}
        />
      )}
    </Section>
  );
}

/** 사람이 누를 다음 단계 (2026-11-13). 규칙 오류는 다시 제출하면 서버가 재검증하므로 없음.
 *  사람이 만든 오류는 '수정 중'으로 만들어지므로 '수정 완료'(RECHECK) 하나. 부서가 없어 OPEN으로 남은 예전 티켓만 부서 배정부터 */
const nextStep = (t: Ticket): ErrorTicketStatus | null =>
  t.error_code !== "OTHER" ? null : t.status === "OPEN" ? "ASSIGNED" : t.status === "ASSIGNED" ? "FIX_IN_PROGRESS" : t.status === "FIX_IN_PROGRESS" ? "RECHECK" : null;

const ticketHint = (t: Ticket) =>
  t.error_code !== "OTHER"
    ? "문서를 바꿔 다시 제출하면 자동으로 재검증됩니다."
    : t.status === "RECHECK"
      ? t.created_stage === "REVIEWER" ? "다시 제출하면 책임자가 승인할 때 해결됩니다." : "다시 제출하면 해결됩니다."
      : "고친 뒤 [수정 완료]를 누르고 다시 제출하세요.";

const CLOSED: ErrorTicketStatus[] = ["RESOLVED", "REJECTED"];
const whenKst = (iso: string) => new Date(iso).toLocaleString("ko-KR", { timeZone: "Asia/Seoul", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hour12: false });

/** Error Item 보완 (2026-11-14): 이 건의 오류 이력(닫힌 것 포함, 최근 순) + 관련 문서 PDF + 열린 오류 처리 */
function ErrorHistory() {
  const ctx = useBackRoomContext();
  const { data, error } = useTickets(ctx.audit_session_id, false);
  const { data: status } = useEvidence(ctx.action_item_id);
  const resolvePdf = usePdfResolver();
  const [openDoc, setOpenDoc] = useState<string | null>(null);
  const change = useEvidenceMutation((v: { t: Ticket; to: ErrorTicketStatus; reason?: string; dept?: string }) =>
    api.changeTicketStatus(v.t, v.to, ctx.actor, { reason: v.reason, assigned_department: v.dept }),
  );
  const mine = (data?.items ?? []).filter((t) => t.action_item_id === ctx.action_item_id).sort((a, b) => b.created_at.localeCompare(a.created_at));
  const docOf = (docId: string | null) => (docId ? status?.selections.find((s) => s.document.document_id === docId) ?? null : null);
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
    <Section title="오류 이력">
      <ErrorLine error={error ?? change.error} />
      <ul className="space-y-1.5">
        {mine.map((t) => {
          const closed = CLOSED.includes(t.status);
          const doc = docOf(t.document_id);
          return (
            <li key={t.id} className={cn("rounded-lg border-2 px-2.5 py-1.5 text-xs", closed ? "border-line opacity-70" : "border-bad/40")}>
              <div className="flex flex-wrap items-center gap-1">
                <span className="text-muted">{whenKst(t.created_at)}</span>
                <Badge tone={closed ? "neutral" : t.severity === "BLOCKING" ? "bad" : "amber"}>{ERROR_LABEL[t.error_code] ?? t.error_code}</Badge>
                <Badge tone={closed ? "neutral" : "navy"}>{TICKET_LABEL[t.status]}</Badge>
                {t.created_stage && <span className="text-muted">{STAGE_LABEL[t.created_stage] ?? t.created_stage}</span>}
              </div>
              <p className="mt-1 break-words">{t.ticket_reason ?? t.message}</p>
              {doc && (
                <div className="mt-1">
                  <Button size="sm" variant="outline" aria-expanded={openDoc === t.id} onClick={() => setOpenDoc(openDoc === t.id ? null : t.id)}>
                    {openDoc === t.id ? "관련 문서 닫기" : `관련 문서 PDF: ${doc.title ?? short(doc.document)}`}
                  </Button>
                  {openDoc === t.id && <div className="mt-2"><InlinePdf document={doc.document} page={1} resolvePdf={resolvePdf} /></div>}
                </div>
              )}
              {!closed && (
                <div className="mt-1 flex flex-wrap items-center gap-1">
                  {nextStep(t) && (
                    <Button size="sm" variant="outline" disabled={change.isPending} onClick={() => move(t, nextStep(t)!)}>
                      {nextStep(t) === "RECHECK" ? "수정 완료" : TICKET_LABEL[nextStep(t)!]}
                    </Button>
                  )}
                  <span className="text-[11px] text-muted">{ticketHint(t)}</span>
                  <Button size="sm" variant="ghost" className="ml-auto" disabled={change.isPending} onClick={() => move(t, "REJECTED")}>잘못 등록(종결)</Button>
                </div>
              )}
            </li>
          );
        })}
        {data && !mine.length && <li className="text-xs text-muted">이 건의 오류 기록이 없습니다.</li>}
      </ul>
    </Section>
  );
}

/** 검토 (2026-11-14): 담당자가 제출한 문서를 PDF로 보고 → 제출(책임자 승인 → QA 검토) / Error Item으로 이관(반려, 사유 필수) */
function ReviewDecision() {
  const ctx = useBackRoomContext();
  const { data, error } = useQaQueue(ctx.audit_session_id);
  const { data: status } = useEvidence(ctx.action_item_id);
  const decide = useEvidenceMutation((v: { decision: "APPROVE" | "REJECT"; reason?: string }) =>
    api.qaDecision(ctx.action_item_id!, v.decision, ctx.actor, v.reason),
  );
  const [rejecting, setRejecting] = useState(false);
  const entry = data?.items.find((q) => q.action_item_id === ctx.action_item_id);
  if (!entry) return error ? <ErrorLine error={error} /> : null;
  const docs = (status?.selections ?? []).filter((s) => s.status === "SUBMITTED").map((s) => ({ ref: s.document, title: s.title ?? short(s.document) }));
  return (
    <Section title="책임자 확인">
      <p className="rounded-lg bg-canvas px-2.5 py-2 text-xs text-muted">담당자가 고른 문서를 열어 보고 제출하거나 Error Item으로 이관하세요. 그 건의 책임자만 결정할 수 있습니다.</p>
      <DocPdfList docs={docs} />
      <div className="flex gap-2">
        <Button size="sm" disabled={decide.isPending} onClick={() => decide.mutate({ decision: "APPROVE" })}>
          <Send className="size-3.5" aria-hidden /> 제출
        </Button>
        <Button size="sm" variant="outline" disabled={decide.isPending} onClick={() => setRejecting(true)}>Error Item으로 이관</Button>
      </div>
      <ErrorLine error={decide.error} />
      {rejecting && (
        <RejectReasonDialog
          title={entry.title}
          heading="Error Item 이관 사유"
          confirmLabel="이관"
          onClose={() => setRejecting(false)}
          onConfirm={(reason) => {
            decide.mutate({ decision: "REJECT", reason });
            setRejecting(false);
          }}
        />
      )}
    </Section>
  );
}

/**
 * 담당자 PDF 업로드 (2026-11-13 ADR-018): 고른 PDF를 올리고 바로 제출 → 검토 중(책임자 검토).
 * fixing(② Error 탭): 이 건의 '수정 중'인 사람이 만든 오류(책임자 반려·QA Fail·문제 보고)를 먼저 '수정 완료'로 바꾼 뒤 올림.
 * 그 건의 담당자만 올릴 수 있습니다(서버가 확인). 업로드 문서는 규칙 자동 판정 없이 책임자·QA가 직접 봅니다.
 */
function UploadPdf({ fixing = false, disabled = false }: { fixing?: boolean; disabled?: boolean }) {
  const ctx = useBackRoomContext();
  const id = ctx.action_item_id;
  const { data: status } = useEvidence(id);
  const { data: tickets } = useTickets(ctx.audit_session_id, true);
  const input = useRef<HTMLInputElement>(null);
  const [notice, setNotice] = useState<{ tone: "ok" | "bad"; text: string } | null>(null);
  const upload = useEvidenceMutation(async (files: File[]) => {
    for (const f of files) await api.uploadEvidence(id!, f, ctx.actor);
  });
  // 2026-11-14: 올리기와 제출을 나눔 — [PDF 올리기]로 붙이고 옆 [제출]로 책임자 검토에 보냄
  const submit = useEvidenceMutation(async () => {
    if (fixing)
      for (const t of (tickets?.items ?? []).filter((x) => x.action_item_id === id && x.error_code === "OTHER" && x.status === "FIX_IN_PROGRESS"))
        await api.changeTicketStatus(t, "RECHECK", ctx.actor, { reason: "보완 PDF 제출" });
    const fresh = await api.getEvidence(id!);
    return api.submitEvidence(id!, fresh.row_version, ctx.actor);
  });
  if (!id) return null;
  const docs = (status?.selections ?? []).filter((x) => x.status !== "EXCLUDED").length;
  const busy = upload.isPending || submit.isPending;

  const pick = (list: FileList | null) => {
    const files = [...(list ?? [])];
    if (input.current) input.current.value = "";
    if (!files.length) return;
    if (files.some((f) => !f.name.toLowerCase().endsWith(".pdf") && f.type !== "application/pdf"))
      return setNotice({ tone: "bad", text: "PDF 파일만 올릴 수 있습니다." });
    setNotice(null);
    upload.mutate(files, { onSuccess: () => setNotice({ tone: "ok", text: `${files.length}개 파일을 올렸습니다 — [제출]을 누르면 책임자 검토로 넘어갑니다.` }) });
  };
  const send = () =>
    submit.mutate(undefined, {
      onSuccess: (r) =>
        setNotice(
          r.validation.passed
            ? { tone: "ok", text: "제출했습니다 — 책임자 검토 중입니다." }
            : { tone: "bad", text: "제출했지만 보완이 필요합니다. 오류 이력을 확인하세요." },
        ),
    });
  return (
    <Section title="PDF 올리기">
      <div className="flex items-center justify-between gap-2 rounded-lg border-2 border-dashed border-line px-2.5 py-2 text-xs">
        <span className="text-muted">
          {disabled
            ? "지금 단계에서는 올릴 수 없습니다. 배정 완료·보완 중(검토 전)일 때 올릴 수 있습니다."
            : `${fixing ? "고친 PDF를 올리고 [제출]을 누르면 오류를 '수정 완료'로 바꾸고 " : "PDF를 올린 뒤 [제출]을 누르면 "}책임자 검토로 넘어갑니다. PDF만, 20MB까지.`}
        </span>
        <input ref={input} type="file" accept="application/pdf,.pdf" multiple className="hidden" aria-label="PDF 파일 고르기" onChange={(e) => pick(e.target.files)} />
        <span className="flex shrink-0 gap-2">
          <Button size="sm" variant="outline" disabled={disabled || busy} onClick={() => input.current?.click()}>
            {upload.isPending ? "올리는 중…" : "PDF 올리기"}
          </Button>
          <Button size="sm" disabled={disabled || busy || !docs} title={docs ? undefined : "먼저 PDF를 올리거나 Top 5에서 문서를 고르세요"} onClick={send}>
            <Send className="size-3.5" aria-hidden /> {submit.isPending ? "제출 중…" : "제출"}
          </Button>
        </span>
      </div>
      {notice && <p className={cn("text-xs", notice.tone === "ok" ? "text-ok" : "text-bad")}>{notice.text}</p>}
      <ErrorLine error={upload.error ?? submit.error} />
    </Section>
  );
}

/**
 * QA 검토 (2026-11-13 ADR-018, 2026-11-14 화면 개편): 책임자 확인 뒤(감사 대기) QA가 제출 문서를 열어 보고 결정합니다.
 *  제출(QA 승인) → 제출 문서 모두 공개 승인(ZIP 기준) → 일정 수립 중 / Error Item으로 이관(QA Fail, 사유) → 담당자 보완 (최종 Fail 아님)
 */
function QaCheck({ onGoToError }: { onGoToError?: (ticketId: string) => void }) {
  const ctx = useBackRoomContext();
  const id = ctx.action_item_id;
  const { data, error } = useQaQueue(ctx.audit_session_id, true);
  const { data: status } = useEvidence(id);
  const decide = useEvidenceMutation((v: { decision: "APPROVE" | "REJECT"; reason?: string }) => api.qaCheck(id!, v.decision, ctx.actor, v.reason));
  const [failing, setFailing] = useState(false);
  const entry = data?.items.find((q) => q.action_item_id === id);
  if (!entry) return error ? <ErrorLine error={error} /> : null;

  const approved = entry.submitted.length > 0 && entry.submitted.every((ref) => entry.release_status[ref.document_id] === "ACTIVE");
  const isQa = ctx.actor.role === "QA";
  const done = approved || decide.isSuccess;
  const locked = !isQa || done || decide.isPending;
  const blockedBy = openBlockingTicketIds(decide.error);
  const titleOf = (ref: DocRef) => status?.selections.find((s) => s.document.document_id === ref.document_id)?.title ?? short(ref);
  return (
    <Section title="QA 검토">
      <div className={cn("rounded-lg px-2.5 py-2 text-xs", approved ? "bg-ok-soft text-ok" : "bg-canvas text-muted")}>
        {approved ? "QA 승인됨 — 일정 수립 중입니다. 일정 담당자가 일정을 잡습니다." : "책임자 확인을 마쳤습니다. 제출 문서를 열어 보고 제출하거나 Error Item으로 이관하세요."}
      </div>
      <DocPdfList docs={entry.submitted.map((ref) => ({ ref, title: titleOf(ref) }))} />
      {/* 2026-11-14: 한 줄 오른쪽에 [제출] [Error Item으로 이관]. 결정은 한 번만 (누르면 둘 다 꺼짐) */}
      <div className="flex items-center justify-between gap-2">
        <p className="text-[11px] text-muted">{done ? "결정했습니다." : "QA 역할만 제출·Error Item 이관을 할 수 있습니다. 한 번만 고를 수 있습니다."}</p>
        <span className="flex shrink-0 gap-2">
          <Button size="sm" disabled={locked} onClick={() => decide.mutate({ decision: "APPROVE" })}>
            <Send className="size-3.5" aria-hidden /> 제출
          </Button>
          <Button size="sm" variant="outline" disabled={locked} onClick={() => setFailing(true)}>Error Item으로 이관</Button>
        </span>
      </div>
      {blockedBy ? (
        <div className="flex items-center justify-between gap-2 rounded-lg bg-bad-soft px-2.5 py-1.5 text-xs text-bad">
          <span>열린 오류 {blockedBy.length}건이 있어 제출(QA 승인)할 수 없습니다.</span>
          {blockedBy[0] && onGoToError && <Button size="sm" variant="outline" onClick={() => onGoToError(blockedBy[0])}>Error Item에서 보기</Button>}
        </div>
      ) : (
        <ErrorLine error={decide.error} />
      )}
      {failing && (
        <RejectReasonDialog
          title="최종 Fail이 아니라 담당자 보완으로 돌아갑니다."
          heading="Error Item 이관 사유 (QA Fail)"
          confirmLabel="이관"
          onClose={() => setFailing(false)}
          onConfirm={(reason) => {
            setFailing(false);
            decide.mutate({ decision: "REJECT", reason });
          }}
        />
      )}
    </Section>
  );
}
