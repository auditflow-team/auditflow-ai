import type { HTMLAttributes } from "react";
import { cn } from "@/shared/lib/utils";

export function Card({ className, ...props }: HTMLAttributes<HTMLDivElement>) {
  return <div className={cn("rounded-2xl border-2 border-line bg-surface", className)} {...props} />;
}

export function CardHeader({ title, extra, className }: { title: string; extra?: React.ReactNode; className?: string }) {
  return (
    <div className={cn("flex items-center justify-between border-b-2 border-line px-4 py-3", className)}>
      <h2 className="text-sm font-bold">{title}</h2>
      {extra}
    </div>
  );
}
