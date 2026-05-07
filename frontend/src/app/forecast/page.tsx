"use client";

// ─────────────────────────────────────────────────────────────────────────────
// /forecast  —  Forecast Command Center
// ─────────────────────────────────────────────────────────────────────────────

import { useEffect, useState } from "react";
import { Activity, Brain, TrendingUp, TrendingDown, Zap, Target } from "lucide-react";
import { Card, CardHeader, CardTitle, CardSubtitle, CardContent } from "@/components/ui/Card";
import { Skeleton } from "@/components/ui/Skeleton";
import { SignalBadge, ConfidenceBadge } from "@/components/ui/Badge";
import { ForecastChart } from "@/components/charts/ForecastChart";
import { BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer, Cell } from "recharts";
import { getForecast, fetchWithMockFallback } from "@/lib/api";
import { mockForecastResponse, MOCK_TOP_DRIVERS } from "@/lib/mock";
import { formatSMP, formatPct, featureLabel } from "@/lib/utils";
import { cn } from "@/lib/utils";
import type { ForecastResponse, HorizonEnum, ModelEnum } from "@/types";
import { HORIZON_OPTIONS, MODEL_OPTIONS } from "@/types";

// ─── Accuracy metrics (static) ────────────────────────────────────────────────

const ACCURACY: Record<HorizonEnum, { mae: number; mape: number; r2: number; dir: number }> = {
  "1d":  { mae: 13.2, mape: 8.3,  r2: 0.55, dir: 74 },
  "7d":  { mae: 18.4, mape: 11.1, r2: 0.49, dir: 68 },
  "30d": { mae: 24.7, mape: 14.8, r2: 0.41, dir: 63 },
  "90d": { mae: 31.2, mape: 18.5, r2: 0.35, dir: 59 },
};

export default function ForecastPage() {
  const [horizon, setHorizon] = useState<HorizonEnum>("7d");
  const [model, setModel] = useState<ModelEnum>("baseline");
  const [data, setData] = useState<ForecastResponse | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    setLoading(true);
    setData(null);
    fetchWithMockFallback(
      () => getForecast({ horizon, model }),
      mockForecastResponse(horizon)
    ).then((d) => { setData(d); setLoading(false); });
  }, [horizon, model]);

  const summary = data?.summary;
  const acc = ACCURACY[horizon];

  return (
    <div className="max-w-7xl mx-auto px-4 sm:px-6 py-8 space-y-6">
      {/* Header */}
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <p className="section-label mb-1">Forecast Command Center</p>
          <h1 className="text-2xl font-bold text-slate-900">Malaysia NEM SMP Forecast</h1>
          <p className="text-slate-500 text-sm mt-1">Spot Market Price · RM/MWh · MYT (UTC+8)</p>
        </div>
        {summary && <SignalBadge signal={summary.procurement_signal} size="lg" />}
      </div>

      {/* Controls */}
      <Card className="p-4">
        <div className="flex flex-wrap gap-6 items-center">
          <div>
            <p className="section-label mb-2">Horizon</p>
            <div className="flex gap-1.5">
              {HORIZON_OPTIONS.map((opt) => (
                <button key={opt.value}
                  onClick={() => setHorizon(opt.value as HorizonEnum)}
                  className={cn("tab-button", horizon === opt.value && "active")}>
                  {opt.label}
                </button>
              ))}
            </div>
          </div>
          <div>
            <p className="section-label mb-2">Model</p>
            <div className="flex gap-1.5">
              {MODEL_OPTIONS.map((opt) => (
                <button key={opt.value}
                  onClick={() => setModel(opt.value as ModelEnum)}
                  className={cn("tab-button", model === opt.value && "active")}>
                  {opt.label}
                </button>
              ))}
            </div>
          </div>
          <div className="ml-auto text-right">
            <p className="section-label">CI Bands</p>
            <p className="text-sm font-medium text-slate-700">{data?.ci_pct ?? 95}% confidence</p>
          </div>
        </div>
      </Card>

      {/* Main chart */}
      <ForecastChart
        series={data?.series ?? []}
        summary={summary}
        horizon={horizon}
        loading={loading}
        showBaseline
        title={`${HORIZON_OPTIONS.find(h => h.value === horizon)?.label} SMP Forecast`}
      />

      {/* Summary cards */}
      <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-4">
        {[
          { label: "Avg SMP",     value: summary ? formatSMP(summary.avg_smp)      : "—", unit: "/MWh",  icon: Zap     },
          { label: "Min",         value: summary ? formatSMP(summary.min_smp)       : "—", unit: "/MWh",  icon: TrendingDown },
          { label: "Max",         value: summary ? formatSMP(summary.max_smp)       : "—", unit: "/MWh",  icon: TrendingUp  },
          { label: "On-peak avg", value: summary ? formatSMP(summary.on_peak_avg)   : "—", unit: "/MWh",  icon: Activity },
          { label: "Off-peak",    value: summary ? formatSMP(summary.off_peak_avg)  : "—", unit: "/MWh",  icon: Activity },
          { label: "Peak prem.",  value: summary ? `+${summary.peak_premium_pct}%` : "—", unit: "",      icon: Target   },
        ].map(({ label, value, unit, icon: Icon }) => (
          <div key={label} className="stat-card text-center">
            <p className="section-label mb-1">{label}</p>
            {loading ? <Skeleton className="h-6 w-16 mx-auto" /> : (
              <p className="text-lg font-bold text-slate-900 tabular-nums">{value}<span className="text-xs font-normal text-slate-500">{unit}</span></p>
            )}
          </div>
        ))}
      </div>

      {/* Drivers + accuracy */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        {/* Top drivers */}
        <Card>
          <CardHeader>
            <CardTitle>Top Forecast Drivers</CardTitle>
            <CardSubtitle>Feature importance from {data?.model_used ?? model} model</CardSubtitle>
          </CardHeader>
          <CardContent>
            <ResponsiveContainer width="100%" height={260}>
              <BarChart
                data={data?.top_drivers ?? MOCK_TOP_DRIVERS}
                layout="vertical"
                margin={{ top: 0, right: 12, left: 4, bottom: 0 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="#f1f5f9" horizontal={false} />
                <XAxis type="number" tick={{ fontSize: 10, fill: "#94a3b8" }} axisLine={false} tickLine={false} tickFormatter={(v) => `${(v * 100).toFixed(0)}%`} />
                <YAxis type="category" dataKey="feature" width={110} tick={{ fontSize: 10, fill: "#64748b" }} axisLine={false} tickLine={false}
                  tickFormatter={(v: string) => featureLabel(v)} />
                <Tooltip formatter={(v: number) => [`${(v * 100).toFixed(1)}%`, "Importance"]} />
                <Bar dataKey="importance" radius={[0, 4, 4, 0]}>
                  {(data?.top_drivers ?? MOCK_TOP_DRIVERS).map((_, idx) => (
                    <Cell key={idx} fill={idx < 3 ? "#3b82f6" : idx < 6 ? "#93c5fd" : "#dbeafe"} />
                  ))}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          </CardContent>
        </Card>

        {/* Accuracy metrics */}
        <Card>
          <CardHeader>
            <CardTitle>Model Accuracy</CardTitle>
            <CardSubtitle>Holdout test set · {ACCURACY[horizon].dir}% directional accuracy</CardSubtitle>
          </CardHeader>
          <CardContent className="space-y-4">
            <div className="grid grid-cols-2 gap-4">
              {[
                { label: "MAE", value: `RM ${acc.mae.toFixed(1)}/MWh`, description: "Mean Absolute Error" },
                { label: "MAPE", value: `${acc.mape.toFixed(1)}%`, description: "Mean Abs % Error" },
                { label: "R²", value: acc.r2.toFixed(2), description: "Variance explained" },
                { label: "Dir. Acc.", value: `${acc.dir}%`, description: "Up/down prediction" },
              ].map(({ label, value, description }) => (
                <div key={label} className="p-4 bg-slate-50 rounded-xl">
                  <p className="text-xs text-slate-500 mb-1">{description}</p>
                  <p className="text-xl font-bold text-slate-900 tabular-nums">{value}</p>
                  <p className="text-xs text-slate-400 mt-0.5">{label}</p>
                </div>
              ))}
            </div>

            <div className="p-4 bg-amber-50 rounded-xl border border-amber-200">
              <p className="text-xs font-medium text-amber-900 mb-1">Disclaimer</p>
              <p className="text-xs text-amber-700 leading-relaxed">
                Forecasts are indicative only. SMP is set by MEDC/ST. Do not use as sole basis for procurement decisions. Accuracy degrades at longer horizons.
              </p>
            </div>

            {/* Confidence */}
            <div className="flex items-center gap-3 pt-2">
              <span className="text-sm text-slate-600">Confidence level:</span>
              <ConfidenceBadge confidence={acc.dir >= 72 ? "HIGH" : acc.dir >= 64 ? "MEDIUM" : "LOW"} />
            </div>
          </CardContent>
        </Card>
      </div>

      {/* Warnings */}
      {data?.warnings && data.warnings.length > 0 && (
        <Card className="border-amber-200 bg-amber-50">
          <CardContent className="py-4">
            {data.warnings.map((w, i) => (
              <p key={i} className="text-sm text-amber-800">⚠️ {w}</p>
            ))}
          </CardContent>
        </Card>
      )}
    </div>
  );
}
