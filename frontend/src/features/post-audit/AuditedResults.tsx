// Post-Audit '감사 완료' 탭 (담당: 유수환, 2026-11-14 화면 피드백)
// Front Room에서 결과(감사 완료 · Pass · Fail)가 기록된 건 목록 + 결과 고치기.
//  - 감사 완료 → Pass / Fail 고르기, Fail(검토 중) → Major / Minor 고르기. 이미 정한 결과도 다시 고를 수 있음(새 줄로 쌓임)
//  - 기록은 QA 서기(SCRIBE)만 (화면 제한 — 서버는 아직 담당자도 받음)
//  - 감사 완료 = result AUDITED, Major/Minor = fail_severity (contracts §5-H, 2026-11-14 팀 확인)
import { useMemo, useState } from "react";
import { Card, CardHeader } from "@/shared/ui/card";
import { Badge } from "@/shared/ui/badge";
import { Button } from "@/shared/ui/button";
import { ApiError } from "@/shared/api/client";
import { cn } from "@/shared/lib/utils";
import { useCurrentActorOption } from "@/app/actor";
import { personName, usePeople } from "@/features/action-items/people";
import { useLiveActionItems } from "@/features/command-center/hooks";
import {
  OUTCOME_LABEL,
  OUTCOME_TONE,
  latestByItem,
  outcomeOf,
  recordValueOf,
  useFrontRoomResults,
  useRecordResult,
  type AuditOutcome,
} from "@/features/front-room/results";

type Filter = "ALL" | AuditOutcome;
const FILTERS: { key: Filter; label: string }[] = [
  { key: "ALL", label: "전체" },
  { key: "AUDITED", label: "감사 완료" },
  { key: "PASS", label: "Pass" },
  { key: "FAIL_CONSIDERING", label: "Fail – 검토 중" },
  { key: "FAIL_MAJOR", label: "Fail – Major" },
  { key: "FAIL_MINOR", label: "Fail – Minor" },
];
const when = (iso: string) => new Date(iso).toLocaleString("ko-KR", { timeZone: "Asia/Seoul", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hour12: false });
const isFail = (o: AuditOutcome) => o.startsWith("FAIL");

export function AuditedResults({ sessionId }: { sessionId: string }) {
  const { data: items = [] } = useLiveActionItems(sessionId);
  const { data: results = [], isLoading } = useFrontRoomResults(sessionId);
  const { data: people = [] } = usePeople();
  const { actor } = useCurrentActorOption();
  const canRecord = actor.role === "SCRIBE";
  const record = useRecordResult(sessionId);
  const [filter, setFilter] = useState<Filter>("ALL");
  const [selected, setSelected] = useState<string | null>(null);

  const rows = useMemo(() => {
    const out: { id: string; no: string; title: string; assignee: string | null; outcome: AuditOutcome; at: string; by: string }[] = [];
    for (const [id, r] of latestByItem(results)) {
      const outcome = outcomeOf(r);
      if (!outcome) continue;
      const item = items.find((i) => i.id === id);
      out.push({ id, no: item?.display_no ?? "—", title: item?.title ?? id, assignee: item?.assignee_id ?? null, outcome, at: r.recorded_at, by: r.recorded_by });
    }
    return out.sort((a, b) => a.no.localeCompare(b.no, "en", { numeric: true }));
  }, [results, items]);

  const counts = (f: Filter) => (f === "ALL" ? rows.length : rows.filter((r) => r.outcome === f).length);
  const shown = filter === "ALL" ? rows : rows.filter((r) => r.outcome === filter);
  const current = rows.find((r) => r.id === selected) ?? null;
  const error = record.error instanceof ApiError ? record.error.message : record.error ? "기록하지 못했습니다. 다시 시도해 주세요" : null;
  const who = (id: string | null) => (id ? personName(people, id) ?? id : "—");
  const save = (o: AuditOutcome) => current && record.mutate({ action_item_id: current.id, ...recordValueOf(o) });

  const choice = (o: AuditOutcome, label: string, variant: "primary" | "danger" | "outline") => (
    <Button key={o} size="sm" variant={current?.outcome === o ? variant : "outline"} disabled={!canRecord || record.isPending || current?.outcome === o} onClick={() => save(o)}>
      {label}
    </Button>
  );

  return (
    <div className="grid min-h-0 gap-4 lg:grid-cols-[minmax(0,1fr)_360px]">
      <Card className="min-h-0">
        <CardHeader title="감사 완료" />
        <div className="flex flex-wrap gap-1.5 border-b border-line px-4 py-2" role="tablist" aria-label="결과 필터">
          {FILTERS.map((f) => (
            <button
              key={f.key}
              role="tab"
              aria-selected={filter === f.key}
              onClick={() => setFilter(f.key)}
              className={cn("rounded-full border px-3 py-1 text-xs", filter === f.key ? "border-navy bg-navy text-white" : "border-line bg-surface text-ink hover:bg-canvas")}
            >
              {f.label} <span className="opacity-70">{counts(f.key)}</span>
            </button>
          ))}
        </div>
        <div className="overflow-auto">
          <table className="w-full text-sm">
            <thead className="text-left text-xs text-muted">
              <tr className="border-b border-line">
                <th className="px-4 py-2 font-medium">번호</th>
                <th className="px-2 py-2 font-medium">Action Item</th>
                <th className="px-2 py-2 font-medium">담당자</th>
                <th className="px-2 py-2 font-medium">결과</th>
                <th className="px-4 py-2 font-medium">기록</th>
              </tr>
            </thead>
            <tbody>
              {shown.map((r) => (
                <tr key={r.id} onClick={() => setSelected(r.id)} className={cn("cursor-pointer border-b border-line hover:bg-canvas", r.id === selected && "bg-navy-soft")}>
                  <td className="px-4 py-2 font-semibold">{r.no}</td>
                  <td className="px-2 py-2">{r.title}</td>
                  <td className="px-2 py-2">{who(r.assignee)}</td>
                  <td className="px-2 py-2">
                    <Badge tone={OUTCOME_TONE[r.outcome]}>{OUTCOME_LABEL[r.outcome]}</Badge>
                  </td>
                  <td className="px-4 py-2 text-xs text-muted">
                    {when(r.at)} · {who(r.by)}
                  </td>
                </tr>
              ))}
              {!shown.length && (
                <tr>
                  <td colSpan={5} className="px-4 py-6 text-center text-sm text-muted">
                    {isLoading ? "불러오는 중…" : rows.length ? "조건에 맞는 건이 없습니다." : "아직 감사 결과가 기록된 건이 없습니다. Front Room 감사 대기 탭에서 기록하면 여기로 넘어옵니다."}
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </Card>

      <Card>
        <CardHeader title="결과 지정" />
        <div className="space-y-3 p-4 text-sm">
          {!current ? (
            <p className="text-muted">왼쪽 목록에서 건을 고르세요.</p>
          ) : (
            <>
              <div>
                <div className="font-semibold">
                  {current.no} {current.title}
                </div>
                <div className="mt-1">
                  <Badge tone={OUTCOME_TONE[current.outcome]}>{OUTCOME_LABEL[current.outcome]}</Badge>
                </div>
              </div>
              <div className="space-y-1">
                <div className="text-xs font-semibold text-muted">Pass / Fail</div>
                <div className="flex gap-2">
                  {choice("PASS", "Pass", "primary")}
                  <Button
                    size="sm"
                    variant={isFail(current.outcome) ? "danger" : "outline"}
                    disabled={!canRecord || record.isPending || isFail(current.outcome)}
                    onClick={() => save("FAIL_CONSIDERING")}
                  >
                    Fail
                  </Button>
                </div>
              </div>
              {isFail(current.outcome) && (
                <div className="space-y-1">
                  <div className="text-xs font-semibold text-muted">Fail 구분</div>
                  <div className="flex gap-2">
                    {choice("FAIL_MAJOR", "Major", "danger")}
                    {choice("FAIL_MINOR", "Minor", "danger")}
                  </div>
                </div>
              )}
              {!canRecord && <p className="text-xs text-muted">결과 지정은 QA 서기만 할 수 있습니다.</p>}
              {error && (
                <p role="alert" className="text-xs text-bad">
                  {error}
                </p>
              )}
            </>
          )}
        </div>
      </Card>
    </div>
  );
}
