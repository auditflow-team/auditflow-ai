// DRAFT Action Item 확인·수정 카드 (contracts §0-4: 사용자 확인 후에만 부서 매핑으로 넘어감)
import { useState } from "react";
import { Check } from "lucide-react";
import { Badge } from "@/shared/ui/badge";
import { Button } from "@/shared/ui/button";
import { SCOPE_FIELDS, type ActionItem, type ScopeField } from "@/shared/contracts";
import { cn } from "@/shared/lib/utils";
import { MOCK_EVIDENCE_TYPES, departmentLabel, departmentOf } from "@/mocks/masterData.mock";
import { useConfirmActionItem, useUpdateActionItem } from "@/features/action-items/hooks";
import { ScopeFields, emptyScope, type ScopeValues } from "./ScopeFields";
import { keywordsFor, splitByKeywords } from "./keywords";

const scopeOf = (item: ActionItem): ScopeValues => ({
  product_code: item.product_code ?? "",
  lot_code: item.lot_code ?? "",
  change_number: item.change_number ?? "",
});
const toNull = (v: string) => (v.trim() ? v.trim().toUpperCase() : null);

export function ActionItemDraftEditor({ item }: { item: ActionItem }) {
  const [title, setTitle] = useState(item.title);
  const [description, setDescription] = useState(item.description);
  const [codes, setCodes] = useState<string[]>(item.evidence_type_codes);
  const [scope, setScope] = useState<ScopeValues>(scopeOf(item));
  const [editDescription, setEditDescription] = useState(false);
  const [deptWarning, setDeptWarning] = useState<string | null>(null);
  const update = useUpdateActionItem();
  const confirm = useConfirmActionItem();

  const scopeDirty = SCOPE_FIELDS.some((f) => toNull(scope[f]) !== item[f]);
  const dirty = title !== item.title || description !== item.description || codes.join() !== item.evidence_type_codes.join() || scopeDirty;
  const valid = title.trim().length > 0 && codes.length > 0;
  const keywords = keywordsFor(description, Object.values(scope), codes);
  const busy = update.isPending || confirm.isPending;
  const error = (update.error ?? confirm.error) as Error | null;

  // Action Item 1개 = 부서 1개 (제안 P1·P2): 이미 고른 증빙과 부서가 다르면 추가하지 않음
  const currentDept = codes.length ? departmentOf(codes[0]) : null;
  const toggle = (c: string) => {
    if (codes.includes(c)) {
      setCodes(codes.filter((x) => x !== c));
      setDeptWarning(null);
      return;
    }
    if (currentDept && departmentOf(c) !== currentDept) {
      setDeptWarning(`${MOCK_EVIDENCE_TYPES.find((t) => t.code === c)?.label ?? c}는 ${departmentLabel(departmentOf(c))} 부서 증빙이라 이 Action Item(${departmentLabel(currentDept)})에 넣을 수 없습니다. 아래 "직접 추가"로 새 Action Item을 만드세요.`);
      return;
    }
    setCodes([...codes, c]);
    setDeptWarning(null);
  };
  const changeScope = (f: ScopeField, v: string) => setScope((s) => ({ ...s, [f]: v }));

  async function handleConfirm() {
    try {
      if (dirty) {
        await update.mutateAsync({
          id: item.id,
          patch: {
            title: title.trim(),
            description,
            evidence_type_codes: codes,
            product_code: toNull(scope.product_code),
            lot_code: toNull(scope.lot_code),
            change_number: toNull(scope.change_number),
          },
        });
      }
      // 빈 범위 칸은 [확인] 한 번에 '제한 없음'으로 보냄 (2026-11-11 변경안, 검토 중). 값 있는 칸은 보내지 않음 (보내면 409)
      await confirm.mutateAsync({ id: item.id, unrestricted_scope_fields: emptyScope(scope) });
    } catch {
      // 오류 메시지는 아래 error로 표시
    }
  }

  return (
    <div className="rounded-lg border border-amber/60 bg-amber-soft/40 p-3">
      <div className="mb-2 flex items-center justify-between">
        <div className="flex items-center gap-1.5">
          {item.display_no && <span className="font-mono text-xs font-semibold text-front">{item.display_no}</span>}
          <Badge tone="amber">{item.source === "LLM" ? "AI 추출 · 확인 대기" : "직접 추가 · 확인 대기"}</Badge>
        </div>
        {dirty && <span className="text-xs text-muted">수정됨</span>}
      </div>

      <input
        value={title}
        onChange={(e) => setTitle(e.target.value)}
        placeholder="Action Item 제목"
        className="mb-2 h-9 w-full rounded-md border border-line bg-surface px-2.5 text-sm font-medium outline-none focus:border-navy"
      />
      {editDescription ? (
        <textarea
          autoFocus
          value={description}
          onChange={(e) => setDescription(e.target.value)}
          onBlur={() => setEditDescription(false)}
          placeholder="설명 (요청 원문 · 대상 제품/Lot/기간)"
          rows={2}
          className="mb-2 w-full resize-none rounded-md border border-navy bg-surface px-2.5 py-1.5 text-sm outline-none"
        />
      ) : (
        <button
          type="button"
          onClick={() => setEditDescription(true)}
          title="눌러서 설명 수정"
          className="mb-2 block w-full rounded-md border border-line bg-surface px-2.5 py-1.5 text-left text-sm leading-relaxed hover:border-navy"
        >
          {description.trim() ? (
            splitByKeywords(description, keywords).map((p, i) =>
              p.hit ? (
                <mark key={i} className="rounded bg-amber-soft px-0.5 font-semibold text-ink">
                  {p.text}
                </mark>
              ) : (
                <span key={i}>{p.text}</span>
              ),
            )
          ) : (
            <span className="text-muted">설명 (요청 원문 · 대상 제품/Lot/기간) — 눌러서 입력</span>
          )}
        </button>
      )}

      <div className="mb-3">
        <div className="mb-1 text-xs text-muted">필요한 증빙 유형</div>
        <div className="flex flex-wrap gap-1">
          {MOCK_EVIDENCE_TYPES.map((t) => {
            const on = codes.includes(t.code);
            const otherDept = !on && currentDept !== null && departmentOf(t.code) !== currentDept;
            return (
              <button
                key={t.code}
                type="button"
                onClick={() => toggle(t.code)}
                title={otherDept ? `${departmentLabel(departmentOf(t.code))} 부서 — 새 Action Item으로 추가` : undefined}
                className={cn(
                  "rounded-md border px-2 py-0.5 text-xs",
                  on ? "border-navy bg-navy text-white" : "border-line bg-surface text-muted hover:border-navy",
                  otherDept && "border-dashed opacity-50",
                )}
              >
                {t.label}
              </button>
            );
          })}
        </div>
        {deptWarning && <p className="mt-1.5 text-xs text-bad">{deptWarning}</p>}
        {currentDept && <p className="mt-1 text-[11px] text-muted">담당 부서: {departmentLabel(currentDept)}</p>}
      </div>

      <ScopeFields values={scope} onChange={changeScope} />

      {error && <p className="mb-2 text-xs text-bad">{error.message}</p>}

      <div className="flex items-center justify-between">
        <span className="text-xs text-muted">
          {!title.trim() || !codes.length ? (
            "제목과 증빙 유형을 입력하세요"
          ) : emptyScope(scope).length === SCOPE_FIELDS.length ? (
            <span className="text-amber">범위가 모두 비어 있어 다른 제품·Lot 문서를 범위로 막지 못합니다 (e2e §5.4 S4) — 필요하면 범위를 펼쳐 입력</span>
          ) : (
            "확인하면 부서가 자동 배정됩니다 · 빈 범위는 제한 없음"
          )}
        </span>
        <Button size="sm" disabled={!valid || busy} onClick={handleConfirm}>
          <Check className="size-4" /> {busy ? "처리 중…" : "확인"}
        </Button>
      </div>
    </div>
  );
}
