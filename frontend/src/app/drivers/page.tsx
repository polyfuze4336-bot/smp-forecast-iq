"use client";

// ─────────────────────────────────────────────────────────────────────────────
// /drivers  —  Driver Analysis
// ─────────────────────────────────────────────────────────────────────────────

import { useEffect, useState } from "react";
import { Flame, Wind, Zap, BarChart3, Info } from "lucide-react";
import { Card, CardHeader, CardTitle, CardSubtitle, CardContent } from "@/components/ui/Card";
import { Skeleton } from "@/components/ui/Skeleton";
import {
  BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer,
  Cell, RadarChart, Radar, PolarGrid, PolarAngleAxis, PolarRadiusAxis
} from "recharts";
import { getForecast, fetchWithMockFallback } from "@/lib/api";
import { mockForecastResponse, MOCK_TOP_DRIVERS } from "@/lib/mock";
import { featureLabel } from "@/lib/utils";
import { cn } from "@/lib/utils";
import type { TopDriver, HorizonEnum } from "@/types";
import { HORIZON_OPTIONS } from "@/types";

// ─── Static driver category groupings ────────────────────────────────────────

const CATEGORIES = [
  {
    id: "fuel",
    label: "Fuel & Commodity",
    description: "Natural gas, coal, and oil price signals. Gas dominates at 42% of Malaysia's grid.",
    icon: Flame,
    color: "orange",
    features: ["gas_price_index", "coal_price", "fuel_mix_gas_pct"],
  },
  {
    id: "demand",
    label: "Demand & Load",
    description: "System demand, industrial load cycles, and historical demand patterns.",
    icon: Zap,
    color: "blue",
    features: ["demand_mw", "demand_lag1d", "demand_lag7d", "industrial_load_pct"],
  },
  {
    id: "supply",
    label: "Supply & Reserve",
    description: "Reserve margin, generation capacity online, and unplanned outages.",
    icon: Wind,
    color: "green",
    features: ["reserve_margin_pct", "scheduled_outage_mw", "renewable_gen_pct"],
  },
  {
    id: "time",
    label: "Temporal Patterns",
    description: "Hour of day, day of week, and seasonality features capture human activity cycles.",
    icon: BarChart3,
    color: "purple",
    features: ["hour_of_day", "is_weekday", "month_sin", "month_cos", "is_peak_hour"],
  },
];

function categoryColor(color: string) {
  const map: Record<string, { bar: string; bg: string; text: string; border: string }> = {
    orange: { bar: "#f97316", bg: "bg-orange-50", text: "text-orange-700", border: "border-orange-200" },
    blue:   { bar: "#3b82f6", bg: "bg-blue-50",   text: "text-blue-700",   border: "border-blue-200"   },
    green:  { bar: "#22c55e", bg: "bg-emerald-50", text: "text-emerald-700",border: "border-emerald-200"},
    purple: { bar: "#a855f7", bg: "bg-purple-50",  text: "text-purple-700", border: "border-purple-200" },
  };
  return map[color];
}

// ─── Radar chart data (static illustrative) ───────────────────────────────────

const radarData = [
  { category: "Gas Price",   impact: 88 },
  { category: "Demand",      impact: 72 },
  { category: "Reserve",     impact: 64 },
  { category: "Coal Price",  impact: 55 },
  { category: "Time/Season", impact: 48 },
  { category: "Renewables",  impact: 34 },
];

// ─── Main ─────────────────────────────────────────────────────────────────────

export default function DriversPage() {
  const [horizon, setHorizon] = useState<HorizonEnum>("7d");
  const [drivers, setDrivers] = useState<TopDriver[]>(MOCK_TOP_DRIVERS);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    setLoading(true);
    fetchWithMockFallback(
      () => getForecast({ horizon, model: "baseline" }),
      mockForecastResponse(horizon)
    ).then((d) => {
      setDrivers(d.top_drivers ?? MOCK_TOP_DRIVERS);
      setLoading(false);
    });
  }, [horizon]);

  const totalImportance = drivers.reduce((s, d) => s + d.importance, 0);

  return (
    <div className="max-w-7xl mx-auto px-4 sm:px-6 py-8 space-y-8">
      {/* Header */}
      <div>
        <p className="section-label mb-1">Driver Analysis</p>
        <h1 className="text-2xl font-bold text-slate-900">What Drives Malaysia NEM SMP?</h1>
        <p className="text-slate-500 text-sm mt-1">Feature importance from gradient boosting model · SHAP values</p>
      </div>

      {/* Horizon selector */}
      <div className="flex gap-1.5">
        {HORIZON_OPTIONS.map((opt) => (
          <button key={opt.value}
            onClick={() => setHorizon(opt.value as HorizonEnum)}
            className={cn("tab-button", horizon === opt.value && "active")}>
            {opt.label}
          </button>
        ))}
      </div>

      {/* Full importance chart */}
      <Card>
        <CardHeader>
          <CardTitle>Feature Importance Ranking</CardTitle>
          <CardSubtitle>Top 10 features · {horizon} horizon · sorted by SHAP mean absolute value</CardSubtitle>
        </CardHeader>
        <CardContent>
          {loading ? (
            Array.from({ length: 6 }).map((_, i) => <Skeleton key={i} className="h-8 mb-2" />)
          ) : (
            <ResponsiveContainer width="100%" height={320}>
              <BarChart
                data={drivers}
                layout="vertical"
                margin={{ top: 4, right: 50, left: 8, bottom: 0 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="#f1f5f9" horizontal={false} />
                <XAxis type="number" tick={{ fontSize: 10, fill: "#94a3b8" }} axisLine={false} tickLine={false}
                  tickFormatter={(v) => `${(v * 100).toFixed(0)}%`} />
                <YAxis type="category" dataKey="feature" width={130} tick={{ fontSize: 11, fill: "#64748b" }}
                  axisLine={false} tickLine={false} tickFormatter={(v: string) => featureLabel(v)} />
                <Tooltip
                  formatter={(v: number) => [`${(v * 100).toFixed(1)}%`, "Importance"]}
                  labelFormatter={(label: string) => featureLabel(label)} />
                <Bar dataKey="importance" radius={[0, 4, 4, 0]} label={{ position: "right", formatter: (v: number) => `${(v * 100).toFixed(0)}%`, fontSize: 10, fill: "#94a3b8" }}>
                  {drivers.map((d, i) => (
                    <Cell key={i} fill={
                      d.feature.includes("gas") || d.feature.includes("fuel") ? "#f97316"
                      : d.feature.includes("demand") ? "#3b82f6"
                      : d.feature.includes("reserve") || d.feature.includes("renewable") ? "#22c55e"
                      : "#a855f7"
                    } />
                  ))}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          )}
        </CardContent>
      </Card>

      {/* Category cards */}
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
        {CATEGORIES.map((cat) => {
          const catDrivers = drivers.filter((d) => cat.features.some((f) => d.feature.includes(f.split("_")[0])));
          const catImportance = catDrivers.reduce((s, d) => s + d.importance, 0);
          const pct = totalImportance > 0 ? (catImportance / totalImportance) * 100 : 0;
          const cfg = categoryColor(cat.color);
          const Icon = cat.icon;
          return (
            <Card key={cat.id} className={cn("border", cfg.border)}>
              <CardContent className="py-5">
                <div className="flex items-start gap-4">
                  <div className={cn("p-2.5 rounded-xl flex-shrink-0", cfg.bg)}>
                    <Icon size={18} className={cfg.text} />
                  </div>
                  <div className="flex-1 min-w-0">
                    <div className="flex items-center justify-between mb-1">
                      <h3 className="font-semibold text-slate-900 text-sm">{cat.label}</h3>
                      <span className={cn("text-sm font-bold tabular-nums", cfg.text)}>{pct.toFixed(0)}%</span>
                    </div>
                    <p className="text-xs text-slate-500 leading-relaxed mb-3">{cat.description}</p>
                    {/* Progress bar */}
                    <div className="h-1.5 bg-slate-100 rounded-full overflow-hidden">
                      <div className="h-full rounded-full transition-all duration-700"
                        style={{ width: `${pct}%`, backgroundColor: cfg.bar }} />
                    </div>
                    {/* Feature list */}
                    {catDrivers.length > 0 && (
                      <div className="mt-3 space-y-1">
                        {(catDrivers).slice(0, 3).map((d) => (
                          <div key={d.feature} className="flex justify-between text-xs">
                            <span className="text-slate-500">{featureLabel(d.feature)}</span>
                            <span className="font-medium text-slate-700">{(d.importance * 100).toFixed(1)}%</span>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                </div>
              </CardContent>
            </Card>
          );
        })}
      </div>

      {/* Radar + insight */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <Card>
          <CardHeader>
            <CardTitle>Driver Impact Radar</CardTitle>
            <CardSubtitle>Relative influence by category (illustrative)</CardSubtitle>
          </CardHeader>
          <CardContent className="flex items-center justify-center py-4">
            <RadarChart cx={180} cy={150} outerRadius={110} width={360} height={300} data={radarData}>
              <PolarGrid stroke="#e2e8f0" />
              <PolarAngleAxis dataKey="category" tick={{ fontSize: 11, fill: "#64748b" }} />
              <PolarRadiusAxis angle={30} domain={[0, 100]} tick={{ fontSize: 9, fill: "#94a3b8" }} />
              <Radar name="Impact" dataKey="impact" stroke="#3b82f6" fill="#3b82f6" fillOpacity={0.2} />
            </RadarChart>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Key Insight</CardTitle>
            <CardSubtitle>What does this mean for your procurement?</CardSubtitle>
          </CardHeader>
          <CardContent className="space-y-4 pt-2">
            {[
              {
                title: "Gas price is the dominant lever",
                detail: "With gas at 42% of generation, a 10% increase in the gas price index typically translates to a 6–9% rise in SMP. Monitor JKM (Japan Korea Marker) as a leading indicator.",
                color: "orange",
              },
              {
                title: "Peak hours command 40–60% premium",
                detail: "08:00–22:00 MYT on weekdays. If your load profile is flexible, shifting 20% of consumption to off-peak can reduce effective energy cost by 12–18%.",
                color: "blue",
              },
              {
                title: "Reserve margin is a risk signal",
                detail: "When reserve margin drops below 20%, scarcity pricing activates. SMP can spike to 400–1,800 RM/MWh. Monitor real-time outage data from ST.",
                color: "green",
              },
            ].map(({ title, detail, color }) => {
              const cfg = categoryColor(color);
              return (
                <div key={title} className={cn("p-4 rounded-xl border", cfg.bg, cfg.border)}>
                  <div className="flex items-start gap-2">
                    <Info size={14} className={cn("mt-0.5 flex-shrink-0", cfg.text)} />
                    <div>
                      <p className={cn("text-xs font-semibold mb-1", cfg.text)}>{title}</p>
                      <p className="text-xs text-slate-600 leading-relaxed">{detail}</p>
                    </div>
                  </div>
                </div>
              );
            })}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
