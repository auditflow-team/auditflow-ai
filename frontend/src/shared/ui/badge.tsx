import { cva, type VariantProps } from "class-variance-authority";
import { cn } from "@/shared/lib/utils";

const badge = cva("inline-flex items-center gap-1 rounded-md px-2 py-0.5 text-xs font-medium whitespace-nowrap", {
  variants: {
    tone: {
      neutral: "bg-canvas text-muted",
      navy: "bg-navy-soft text-navy",
      amber: "bg-amber-soft text-amber",
      ok: "bg-ok-soft text-ok",
      bad: "bg-bad-soft text-bad",
      front: "bg-front-soft text-front",
    },
  },
  defaultVariants: { tone: "neutral" },
});

export function Badge({ tone, className, children }: VariantProps<typeof badge> & { className?: string; children: React.ReactNode }) {
  return <span className={cn(badge({ tone }), className)}>{children}</span>;
}
