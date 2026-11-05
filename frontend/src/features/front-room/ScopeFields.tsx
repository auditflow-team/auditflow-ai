// 검증·검색 범위 입력 (contracts §3.1, 2026-11-05 합의)
// - 값을 넣거나, 빈 칸이면 "제한 없음(범위 검사 안 함)"을 체크해야 확정 가능
// - 화면 체크와 별개로 서버도 같은 조건을 다시 확인함 (409 INVALID_STATE_TRANSITION)
import { SCOPE_FIELDS, type ScopeField } from "@/shared/contracts";
import { cn } from "@/shared/lib/utils";

export const SCOPE_LABEL: Record<ScopeField, { label: string; placeholder: string }> = {
  product_code: { label: "제품", placeholder: "예) P-01" },
  lot_code: { label: "Lot", placeholder: "예) L-2507" },
  change_number: { label: "변경번호", placeholder: "예) CHG-2507" },
};

export type ScopeValues = Record<ScopeField, string>;

/** 빈 칸인데 '제한 없음'도 체크하지 않은 칸 */
export const missingScope = (values: ScopeValues, unrestricted: ScopeField[]) =>
  SCOPE_FIELDS.filter((f) => !values[f].trim() && !unrestricted.includes(f));

interface Props {
  values: ScopeValues;
  unrestricted: ScopeField[];
  onChange: (field: ScopeField, value: string) => void;
  onToggleUnrestricted: (field: ScopeField) => void;
}

export function ScopeFields({ values, unrestricted, onChange, onToggleUnrestricted }: Props) {
  return (
    <div className="mb-3">
      <div className="mb-1 text-xs text-muted">검증·검색 범위</div>
      <div className="grid grid-cols-3 gap-2">
        {SCOPE_FIELDS.map((f) => {
          const empty = !values[f].trim();
          const free = unrestricted.includes(f);
          const needs = empty && !free;
          return (
            <div key={f}>
              <label className="mb-0.5 block text-[11px] font-medium text-ink">{SCOPE_LABEL[f].label}</label>
              <input
                value={values[f]}
                onChange={(e) => onChange(f, e.target.value)}
                disabled={free}
                placeholder={free ? "제한 없음" : SCOPE_LABEL[f].placeholder}
                className={cn(
                  "h-8 w-full rounded-md border bg-surface px-2 text-xs outline-none focus:border-navy disabled:bg-canvas disabled:text-muted",
                  needs ? "border-bad/60" : "border-line",
                )}
              />
              <label className={cn("mt-1 flex items-center gap-1 text-[11px]", empty ? "text-muted" : "text-muted/40")}>
                <input type="checkbox" checked={free} disabled={!empty} onChange={() => onToggleUnrestricted(f)} className="accent-navy" />
                제한 없음
              </label>
            </div>
          );
        })}
      </div>
    </div>
  );
}
