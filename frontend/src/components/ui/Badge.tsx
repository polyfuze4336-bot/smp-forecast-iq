// ─────────────────────────────────────────────────────────────────────────────
// components/ui/Badge.tsx  —  Procurement signal + confidence badges
// ─────────────────────────────────────────────────────────────────────────────

import { cn } from "@/lib/utils";
import { SIGNAL_CONFIG, CONFIDENCE_CONFIG } from "@/lib/utils";
import type { ProcurementSignal, ConfidenceLevel } from "@/types";

interface SignalBadgeProps {
  signal: ProcurementSignal;
  size?: "sm" | "md" | "lg";
}

export function SignalBadge({ signal, size = "md" }: SignalBadgeProps) {
  const cfg = SIGNAL_CONFIG[signal];
  const sizeClass = size === "sm" ? "text-xs px-2 py-0.5" : size === "lg" ? "text-sm px-4 py-1.5" : "text-xs px-3 py-1";

  return (
    <span
      className={cn(
        "inline-flex items-center gap-1.5 rounded-full font-semibold border",
        cfg.bg, cfg.color, cfg.border, sizeClass
      )}
    >
      <span className={cn("h-1.5 w-1.5 rounded-full", cfg.dot)} />
      {cfg.label}
    </span>
  );
}

interface ConfidenceBadgeProps {
  confidence: ConfidenceLevel;
}

export function ConfidenceBadge({ confidence }: ConfidenceBadgeProps) {
  const cfg = CONFIDENCE_CONFIG[confidence];
  return (
    <span className={cn("inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-medium", cfg.bg, cfg.color)}>
      {cfg.label}
    </span>
  );
}
