import type { HTMLAttributes } from "react";
import { cn } from "@/shared/lib/utils";

export function Card({ className, ...props }: HTMLAttributes<HTMLDivElement>) {
  return <div className={cn("rounded-xl border border-line bg-surface", className)} {...props} />;
}

export function CardHeader({ title, extra, className }: { title: string; extra?: React.ReactNode; className?: string }) {
  return (
    <div className={cn("flex items-center justify-between border-b border-line px-4 py-3", className)}>
      <h2 className="text-sm font-semibold">{title}</h2>
      {extra}
    </div>
  );
}
