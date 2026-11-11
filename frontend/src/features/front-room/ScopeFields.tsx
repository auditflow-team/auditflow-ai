// 검증·검색 범위 (contracts §3.1). 2026-11-11 유수환 변경안 (검토 중 — 신예림·최윤지 확인 필요):
// - 범위 칸은 요청문에서 자동 추출한 값을 접어 두고 요약만 보여 줌. 필요할 때만 펼쳐 수정
// - 빈 칸은 [확인] 한 번에 '제한 없음'으로 함께 보냄 (칸마다 체크하지 않음). 서버 확인(unrestricted_scope_fields)은 그대로
import { SCOPE_FIELDS, type ScopeField } from "@/shared/contracts";
import { cn } from "@/shared/lib/utils";

export const SCOPE_LABEL: Record<ScopeField, { label: string; placeholder: string }> = {
  product_code: { label: "제품", placeholder: "예) P-01" },
  lot_code: { label: "Lot", placeholder: "예) L-2507" },
  change_number: { label: "변경번호", placeholder: "예) CHG-2507" },
};

export type ScopeValues = Record<ScopeField, string>;

/** 빈 칸 = 확인 때 '제한 없음'으로 보낼 칸 */
export const emptyScope = (values: ScopeValues): ScopeField[] => SCOPE_FIELDS.filter((f) => !values[f].trim());

interface Props {
  values: ScopeValues;
  onChange: (field: ScopeField, value: string) => void;
}

export function ScopeFields({ values, onChange }: Props) {
  return (
    <details className="group mb-3 rounded-md border border-line bg-surface">
      <summary className="flex cursor-pointer list-none flex-wrap items-center gap-1.5 px-2.5 py-1.5 text-xs text-muted">
        <span>검증·검색 범위 (자동 추출)</span>
        {SCOPE_FIELDS.map((f) => (
          <span key={f} className={cn("rounded px-1.5 py-0.5", values[f].trim() ? "bg-navy-soft font-semibold text-navy" : "bg-canvas")}>
            {SCOPE_LABEL[f].label} {values[f].trim() || "제한 없음"}
          </span>
        ))}
        <span className="ml-auto text-[11px] underline group-open:hidden">수정</span>
        <span className="ml-auto hidden text-[11px] underline group-open:inline">접기</span>
      </summary>
      <div className="grid grid-cols-3 gap-2 border-t border-line px-2.5 py-2">
        {SCOPE_FIELDS.map((f) => (
          <label key={f} className="block">
            <span className="mb-0.5 block text-[11px] font-medium text-ink">{SCOPE_LABEL[f].label}</span>
            <input
              value={values[f]}
              onChange={(e) => onChange(f, e.target.value)}
              placeholder={`${SCOPE_LABEL[f].placeholder} · 비우면 제한 없음`}
              className="h-8 w-full rounded-md border border-line bg-surface px-2 text-xs outline-none focus:border-navy"
            />
          </label>
        ))}
      </div>
    </details>
  );
}
