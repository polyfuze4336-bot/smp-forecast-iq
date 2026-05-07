"use client";

// ─────────────────────────────────────────────────────────────────────────────
// ForecastChart — Malaysia NEM SMP forecast visualisation
// ─────────────────────────────────────────────────────────────────────────────

import {
  ComposedChart,
  Area,
  Line,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  ResponsiveContainer,
  ReferenceLine,
} from "recharts";
import { Card, CardHeader, CardTitle, CardSubtitle, CardContent } from "@/components/ui/Card";
import { ChartSkeleton } from "@/components/ui/Skeleton";
import { SignalBadge } from "@/components/ui/Badge";
import { formatMYT, formatSMP, smpColor } from "@/lib/utils";
import type { ForecastSeries, ForecastSummary, HorizonEnum } from "@/types";

// ─── Tooltip ──────────────────────────────────────────────────────────────────

interface TooltipProps {
  active?: boolean;
  payload?: Array<{ name: string; value: number; color: string }>;
  label?: string;
}

function CustomTooltip({ active, payload, label }: TooltipProps) {
  if (!active || !payload?.length || !label) return null;

  const smp = payload.find((p) => p.name === "SMP")?.value;
  const lower = payload.find((p) => p.name === "Lower")?.value;
  const upper = payload.find((p) => p.name === "Upper")?.value;

  return (
    <div className="bg-white border border-slate-200 rounded-xl p-3 text-xs shadow-lg min-w-[160px]">
      <p className="text-slate-500 mb-2 font-medium">
        {label}
      </p>
      {smp != null && (
        <div className="flex justify-between gap-4 items-center">
          <span className="text-slate-600">SMP</span>
          <span style={{ color: smpColor(smp) }} className="font-bold tabular-nums">
            {formatSMP(smp)} /MWh
          </span>
        </div>
      )}
      {lower != null && upper != null && (
        <div className="flex justify-between gap-4 mt-1">
          <span className="text-slate-400">95% CI</span>
          <span className="text-slate-500 tabular-nums">
            {formatSMP(lower)}–{formatSMP(upper)}
          </span>
        </div>
      )}
    </div>
  );
}

// ─── Main Component ───────────────────────────────────────────────────────────

interface ForecastChartProps {
  series: ForecastSeries[];
  summary?: ForecastSummary;
  horizon: HorizonEnum;
  loading?: boolean;
  title?: string;
  showBaseline?: boolean;
}

export function ForecastChart({
  series,
  summary,
  horizon,
  loading = false,
  title = "SMP Forecast",
  showBaseline = true,
}: ForecastChartProps) {
  // Downsample for longer horizons to keep chart readable
  const chartData =
    horizon === "90d" ? series.filter((_, i) => i % 3 === 0)
    : horizon === "30d" ? series.filter((_, i) => i % 2 === 0)
    : series;

  const avgSmp = summary?.avg_smp ?? (
    series.length ? Math.round(series.reduce((a, b) => a + b.smp_rm_per_mwh, 0) / series.length) : null
  );

  const tickFormat = (v: string) => {
    try {
      const d = new Date(v);
      if (horizon === "1d") return d.toLocaleTimeString("en-MY", { hour: "2-digit", minute: "2-digit", timeZone: "Asia/Kuala_Lumpur" });
      if (horizon === "7d") return d.toLocaleDateString("en-MY", { weekday: "short", timeZone: "Asia/Kuala_Lumpur" });
      return d.toLocaleDateString("en-MY", { day: "numeric", month: "short" });
    } catch {
      return v;
    }
  };

  const tickInterval =
    horizon === "1d" ? 5
    : horizon === "7d" ? 12
    : 4;

  return (
    <Card>
      <CardHeader>
        <div>
          <CardTitle>{title}</CardTitle>
          <CardSubtitle>
            Malaysia NEM · {horizon.toUpperCase()} horizon · 95% confidence interval
          </CardSubtitle>
        </div>
        <div className="flex items-center gap-3">
          {avgSmp != null && (
            <div className="text-right">
              <p className="text-xs text-slate-500">Avg SMP</p>
              <p className="text-lg font-bold tabular-nums" style={{ color: smpColor(avgSmp) }}>
                {formatSMP(avgSmp)}
                <span className="text-xs font-normal text-slate-500 ml-1">/MWh</span>
              </p>
            </div>
          )}
          {summary?.procurement_signal && (
            <SignalBadge signal={summary.procurement_signal} />
          )}
        </div>
      </CardHeader>

      <CardContent className="pt-2">
        {loading ? (
          <ChartSkeleton height={280} />
        ) : (
          <ResponsiveContainer width="100%" height={280}>
            <ComposedChart data={chartData} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
              <defs>
                <linearGradient id="smpGrad" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="5%" stopColor="#3b82f6" stopOpacity={0.15} />
                  <stop offset="95%" stopColor="#3b82f6" stopOpacity={0} />
                </linearGradient>
                <linearGradient id="ciGrad" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="5%" stopColor="#94a3b8" stopOpacity={0.1} />
                  <stop offset="95%" stopColor="#94a3b8" stopOpacity={0} />
                </linearGradient>
              </defs>

              <CartesianGrid strokeDasharray="3 3" stroke="#f1f5f9" />

              <XAxis
                dataKey="timestamp"
                tickFormatter={tickFormat}
                tick={{ fontSize: 11, fill: "#94a3b8" }}
                axisLine={false}
                tickLine={false}
                interval={tickInterval}
              />
              <YAxis
                tickFormatter={(v) => `${v}`}
                tick={{ fontSize: 11, fill: "#94a3b8" }}
                axisLine={false}
                tickLine={false}
                width={44}
                label={{ value: "RM/MWh", angle: -90, position: "insideLeft", offset: 10, style: { fontSize: 10, fill: "#94a3b8" } }}
              />

              <Tooltip
                content={<CustomTooltip />}
                cursor={{ stroke: "#e2e8f0", strokeWidth: 1 }}
              />

              {/* 95% CI area */}
              <Area
                type="monotone"
                dataKey="upper_95"
                name="Upper"
                fill="url(#ciGrad)"
                stroke="none"
                legendType="none"
              />
              <Area
                type="monotone"
                dataKey="lower_95"
                name="Lower"
                fill="white"
                stroke="none"
                legendType="none"
              />

              {/* Baseline procurement threshold */}
              {showBaseline && (
                <ReferenceLine
                  y={184}
                  stroke="#f59e0b"
                  strokeDasharray="4 4"
                  strokeWidth={1.5}
                  label={{ value: "Baseline 184", position: "insideTopRight", fontSize: 10, fill: "#f59e0b" }}
                />
              )}

              {/* SMP forecast line */}
              <Line
                type="monotone"
                dataKey="smp_rm_per_mwh"
                name="SMP"
                stroke="#3b82f6"
                strokeWidth={2}
                dot={false}
                activeDot={{ r: 4, fill: "#3b82f6", stroke: "white", strokeWidth: 2 }}
              />
            </ComposedChart>
          </ResponsiveContainer>
        )}

        {/* Peak / off-peak legend */}
        {!loading && summary && (
          <div className="flex items-center gap-4 mt-2 pt-3 border-t border-slate-100">
            <div className="flex items-center gap-1.5">
              <div className="h-0.5 w-4 bg-blue-500 rounded" />
              <span className="text-xs text-slate-500">Forecast SMP</span>
            </div>
            <div className="flex items-center gap-1.5">
              <div className="h-0.5 w-4 border-t-2 border-dashed border-amber-500 rounded" />
              <span className="text-xs text-slate-500">Procurement baseline (184 RM)</span>
            </div>
            <div className="ml-auto flex items-center gap-3 text-xs text-slate-500">
              <span>On-peak: <strong className="text-slate-700">{formatSMP(summary.on_peak_avg)}</strong></span>
              <span>Off-peak: <strong className="text-slate-700">{formatSMP(summary.off_peak_avg)}</strong></span>
              <span className="text-amber-600">+{summary.peak_premium_pct}% premium</span>
            </div>
          </div>
        )}
      </CardContent>
    </Card>
  );
}


// (old ERCOT chart code removed)

