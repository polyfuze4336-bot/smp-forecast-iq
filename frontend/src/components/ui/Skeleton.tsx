// ─────────────────────────────────────────────────────────────────────────────
// components/ui/Skeleton.tsx  —  Loading placeholders
// ─────────────────────────────────────────────────────────────────────────────

import { cn } from "@/lib/utils";

interface SkeletonProps {
  className?: string;
}

export function Skeleton({ className }: SkeletonProps) {
  return (
    <div className={cn("animate-pulse rounded-md bg-slate-200", className)} />
  );
}

export function CardSkeleton() {
  return (
    <div className="rounded-2xl border border-slate-200 bg-white p-5 space-y-3">
      <Skeleton className="h-4 w-32" />
      <Skeleton className="h-8 w-24" />
      <Skeleton className="h-3 w-40" />
    </div>
  );
}

export function ChartSkeleton({ height = 280 }: { height?: number }) {
  return (
    <div className="flex items-end gap-1 px-4" style={{ height }}>
      {[60, 80, 55, 90, 70, 85, 65, 95, 72, 88, 50, 78].map((h, i) => (
        <div
          key={i}
          className="flex-1 rounded-t animate-pulse bg-slate-200"
          style={{ height: `${h}%` }}
        />
      ))}
    </div>
  );
}
