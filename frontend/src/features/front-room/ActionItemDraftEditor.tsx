// DRAFT Action Item 확인·수정 카드 (contracts §0-4: 사용자 확인 후에만 부서 매핑으로 넘어감)
import { useLayoutEffect, useRef, useState } from "react";
import { Check, Trash2 } from "lucide-react";
import { Badge } from "@/shared/ui/badge";
import { Button } from "@/shared/ui/button";
import type { ActionItem } from "@/shared/contracts";
import { cn } from "@/shared/lib/utils";
import { MOCK_EVIDENCE_TYPES, departmentLabel, departmentOf } from "@/mocks/masterData.mock";
import { useConfirmActionItem, useDiscardActionItem, useUpdateActionItem } from "@/features/action-items/hooks";
import { DISCARD_SUPPORTED } from "@/features/action-items/api";
import { emptyScope, type ScopeValues } from "./ScopeFields";
import { keywordsFor, splitByKeywords } from "./keywords";

const scopeOf = (item: ActionItem): ScopeValues => ({
  product_code: item.product_code ?? "",
  lot_code: item.lot_code ?? "",
  change_number: item.change_number ?? "",
});

export function ActionItemDraftEditor({ item }: { item: ActionItem }) {
  const [title, setTitle] = useState(item.title);
  const [description, setDescription] = useState(item.description);
  const [codes, setCodes] = useState<string[]>(item.evidence_type_codes);
  // 범위(제품·Lot·변경번호)는 화면에 보이지 않음 (2026-11-11). 자동 추출 값을 그대로 쓰고, 설명에서 키워드로만 강조
  const scope = scopeOf(item);
  const field = useRef<HTMLTextAreaElement>(null);
  // 내용만큼 높이를 늘려 스크롤바가 생기지 않게 (스크롤바가 생기면 뒤 강조 층과 줄바꿈이 어긋남)
  useLayoutEffect(() => {
    const el = field.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${el.scrollHeight}px`;
  }, [description]);
  const [deptWarning, setDeptWarning] = useState<string | null>(null);
  const update = useUpdateActionItem();
  const confirm = useConfirmActionItem();
  const discard = useDiscardActionItem();

  const dirty = title !== item.title || description !== item.description || codes.join() !== item.evidence_type_codes.join();
  const valid = title.trim().length > 0 && codes.length > 0;
  const keywords = keywordsFor(description, Object.values(scope), codes);
  const busy = update.isPending || confirm.isPending || discard.isPending;
  const error = (update.error ?? confirm.error ?? discard.error) as Error | null;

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

  async function handleConfirm() {
    try {
      if (dirty) {
        await update.mutateAsync({
          id: item.id,
          patch: {
            title: title.trim(),
            description,
            evidence_type_codes: codes, // 범위 칸은 보내지 않음 → 서버의 추출 값 유지
          },
        });
      }
      // 추출 값이 있는 칸은 그대로 검색·Rule Engine 범위로 쓰임 (RAG 필터 유지).
      // 추출 값이 없는 칸만 '제한 없음'으로 보냄 (2026-11-11 변경안, 검토 중). 값 있는 칸은 보내지 않음 (보내면 409)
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
      {/* 설명: 바로 입력 가능 + 키워드 강조 (뒤에 같은 글자를 그린 층을 깔고, 입력 칸 글자는 투명).
          강조는 굵기 대신 배경색 — 굵게 하면 글자 폭이 달라져 커서 위치가 어긋남 (2026-11-11) */}
      <div className="relative mb-2 rounded-md bg-surface">
        <div
          aria-hidden
          className="pointer-events-none absolute inset-0 overflow-hidden whitespace-pre-wrap break-words rounded-md border border-transparent px-2.5 py-1.5 text-sm leading-relaxed text-ink"
        >
          {splitByKeywords(description, keywords).map((p, i) =>
            p.hit ? (
              <mark key={i} className="rounded-sm bg-amber-soft text-front">
                {p.text}
              </mark>
            ) : (
              <span key={i}>{p.text}</span>
            ),
          )}
          {"\n"}
        </div>
        <textarea
          ref={field}
          value={description}
          onChange={(e) => setDescription(e.target.value)}
          placeholder="설명 (요청 원문 · 대상 제품/Lot/기간) — [확인] 때 저장"
          rows={2}
          aria-label="설명"
          className="relative block w-full resize-none overflow-hidden rounded-md border border-line bg-transparent px-2.5 py-1.5 text-sm leading-relaxed text-transparent caret-ink outline-none placeholder:text-muted focus:border-navy"
        />
      </div>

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


      {error && <p className="mb-2 text-xs text-bad">{error.message}</p>}

      <div className="flex items-center justify-between gap-2">
        <span className="text-xs text-muted">{!title.trim() || !codes.length ? "제목과 증빙 유형을 입력하세요" : "확인하면 부서가 자동 배정됩니다"}</span>
        <span className="flex shrink-0 gap-1.5">
          {/* [MOCK] 삭제는 MOCK에서만 동작 — 서버 기능은 신예림 합의 후 (contracts §3.1 PROPOSED) */}
          <Button
            size="sm"
            variant="outline"
            disabled={busy || !DISCARD_SUPPORTED}
            title={DISCARD_SUPPORTED ? "[MOCK] 이 Action Item만 삭제 (대화 내용은 남음)" : "서버 기능 준비 중 — 지금은 MOCK 모드에서만 삭제할 수 있습니다"}
            onClick={() => discard.mutate(item.id)}
          >
            <Trash2 className="size-4" /> {discard.isPending ? "삭제 중…" : "삭제"}
          </Button>
          <Button size="sm" disabled={!valid || busy} onClick={handleConfirm}>
            <Check className="size-4" /> {confirm.isPending || update.isPending ? "처리 중…" : "확인"}
          </Button>
        </span>
      </div>
    </div>
  );
}
