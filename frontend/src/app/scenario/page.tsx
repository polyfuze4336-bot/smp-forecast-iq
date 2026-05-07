"use client";

// ─────────────────────────────────────────────────────────────────────────────
// /scenario  —  Scenario Simulator
// ─────────────────────────────────────────────────────────────────────────────

import { useEffect, useState, useCallback } from "react";
import * as Slider from "@radix-ui/react-slider";
import { TrendingUp, TrendingDown, Zap, Brain, RefreshCw } from "lucide-react";
import { Card, CardHeader, CardTitle, CardSubtitle, CardContent } from "@/components/ui/Card";
import { Skeleton } from "@/components/ui/Skeleton";
import { ForecastChart } from "@/components/charts/ForecastChart";
import {
  ComposedChart, Line, XAxis, YAxis, CartesianGrid, Tooltip,
  ReferenceLine, Legend, ResponsiveContainer, Area
} from "recharts";
import { getScenarioForecast, aiExplain, fetchWithMockFallback } from "@/lib/api";
import { mockScenarioResponse, MOCK_AI_EXPLAIN } from "@/lib/mock";
import { formatSMP, formatPct } from "@/lib/utils";
import { cn } from "@/lib/utils";
import type { ScenarioResponse, HorizonEnum } from "@/types";
import { HORIZON_OPTIONS } from "@/types";

// ─── Slider component ─────────────────────────────────────────────────────────

function PctSlider({
  label, description, value, onChange, min = -50, max = 50, color = "blue"
}: {
  label: string; description: string; value: number;
  onChange: (v: number) => void; min?: number; max?: number; color?: string;
}) {
  const trackColor = color === "orange" ? "bg-orange-100" : color === "green" ? "bg-emerald-100" : "bg-blue-100";
  const thumbColor = color === "orange" ? "bg-orange-500" : color === "green" ? "bg-emerald-500" : "bg-blue-600";
  const rangeColor = color === "orange" ? "bg-orange-400" : color === "green" ? "bg-emerald-400" : "bg-blue-500";

  return (
    <div className="mb-5">
      <div className="flex items-center justify-between mb-1.5">
        <p className="text-sm font-medium text-slate-700">{label}</p>
        <span className={cn("text-sm font-bold tabular-nums",
          value > 0 ? "text-red-600" : value < 0 ? "text-emerald-600" : "text-slate-500")}>
          {value > 0 ? "+" : ""}{value}%
        </span>
      </div>
      <p className="text-xs text-slate-400 mb-2.5">{description}</p>
      <Slider.Root
        value={[value]} onValueChange={([v]) => onChange(v)}
        min={min} max={max} step={1}
        className="relative flex items-center select-none touch-none w-full h-5"
      >
        <Slider.Track className={cn("relative grow rounded-full h-1.5", trackColor)}>
          <Slider.Range className={cn("absolute h-full rounded-full", rangeColor)} />
        </Slider.Track>
        <Slider.Thumb className={cn(
          "block h-4 w-4 rounded-full border-2 border-white shadow-md cursor-grab active:cursor-grabbing focus:outline-none focus:ring-2 focus:ring-offset-1",
          thumbColor, "focus:ring-blue-400"
        )} />
      </Slider.Root>
      <div className="flex justify-between text-xs text-slate-300 mt-0.5">
        <span>{min}%</span><span>0</span><span>+{max}%</span>
      </div>
    </div>
  );
}

// ─── Delta card ───────────────────────────────────────────────────────────────

function DeltaCard({ label, base, scenario, unit = "/MWh" }: {
  label: string; base?: number; scenario?: number; unit?: string;
}) {
  const delta = (base != null && scenario != null) ? scenario - base : null;
  const pct = (base != null && base > 0 && delta != null) ? (delta / base) * 100 : null;
  return (
    <div className="stat-card text-center">
      <p className="section-label mb-2">{label}</p>
      {base == null ? <Skeleton className="h-6 mx-auto w-20" /> : (
        <>
          <p className="text-lg font-bold text-slate-900 tabular-nums">{formatSMP(scenario!)}<span className="text-xs text-slate-500">{unit}</span></p>
          <p className="text-xs text-slate-400 tabular-nums">Base: {formatSMP(base)}</p>
          {delta != null && (
            <p className={cn("text-xs font-semibold mt-1 flex items-center justify-center gap-0.5",
              delta > 0 ? "text-red-500" : "text-emerald-600")}>
              {delta > 0 ? <TrendingUp size={11} /> : <TrendingDown size={11} />}
              {formatSMP(Math.abs(delta))} ({pct != null ? formatPct(pct) : "—"})
            </p>
          )}
        </>
      )}
    </div>
  );
}

// ─── Main ─────────────────────────────────────────────────────────────────────

export default function ScenarioPage() {
  const [horizon, setHorizon] = useState<HorizonEnum>("7d");
  const [gasPct, setGasPct] = useState(0);
  const [demandPct, setDemandPct] = useState(0);
  const [coalPct, setCoalPct] = useState(0);
  const [genPct, setGenPct] = useState(0);
  const [renewPct, setRenewPct] = useState(0);

  const [data, setData] = useState<ScenarioResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [aiText, setAiText] = useState<string | null>(null);
  const [aiLoading, setAiLoading] = useState(false);

  const run = useCallback(() => {
    setLoading(true);
    setData(null);
    setAiText(null);
    fetchWithMockFallback(
      () => getScenarioForecast({
        horizon,
        gas_price_change_pct: gasPct,
        demand_growth_pct: demandPct,
        coal_price_change_pct: coalPct,
        available_generation_change_pct: genPct,
        renewable_mix_change_pct: renewPct,
      }),
      mockScenarioResponse(horizon, gasPct, demandPct)
    ).then((d) => {
      setData(d);
      setLoading(false);
      // fetch AI explanation
      setAiLoading(true);
      fetchWithMockFallback(
        () => aiExplain({ explain_type: "scenario_impact", scenario_result: { delta: d.delta } }),
        MOCK_AI_EXPLAIN["scenario_impact"]
      ).then((r) => {
        setAiText(r.explanation);
        setAiLoading(false);
      });
    });
  }, [horizon, gasPct, demandPct, coalPct, genPct, renewPct]);

  useEffect(() => { run(); }, []);

  // Merge series for overlay chart
  const overlayData = data
    ? data.base.series.slice(0, 48).map((b, i) => ({
        timestamp: b.timestamp,
        base: b.smp_rm_per_mwh,
        scenario: data.scenario.series[i]?.smp_rm_per_mwh ?? b.smp_rm_per_mwh,
      }))
    : [];

  return (
    <div className="max-w-7xl mx-auto px-4 sm:px-6 py-8 space-y-6">
      {/* Header */}
      <div>
        <p className="section-label mb-1">Scenario Simulator</p>
        <h1 className="text-2xl font-bold text-slate-900">Stress-Test Your Energy Budget</h1>
        <p className="text-slate-500 text-sm mt-1">Adjust drivers below to see their combined impact on SMP</p>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        {/* Controls */}
        <Card>
          <CardHeader>
            <CardTitle>Scenario Controls</CardTitle>
            <CardSubtitle>Drag sliders to adjust inputs</CardSubtitle>
          </CardHeader>
          <CardContent className="pt-2">
            {/* Horizon */}
            <div className="mb-5">
              <p className="section-label mb-2">Forecast Horizon</p>
              <div className="flex gap-1.5 flex-wrap">
                {HORIZON_OPTIONS.map((opt) => (
                  <button key={opt.value}
                    onClick={() => setHorizon(opt.value as HorizonEnum)}
                    className={cn("tab-button", horizon === opt.value && "active")}>
                    {opt.label}
                  </button>
                ))}
              </div>
            </div>

            <PctSlider label="Gas Price Index" description="JPY/MWh LNG index change" value={gasPct} onChange={setGasPct} color="orange" />
            <PctSlider label="Electricity Demand" description="System peak demand change" value={demandPct} onChange={setDemandPct} color="blue" />
            <PctSlider label="Coal Price" description="Coal benchmark price change" value={coalPct} onChange={setCoalPct} color="orange" />
            <PctSlider label="Generation Capacity" description="Available generation change" value={genPct} onChange={setGenPct} min={-30} max={30} color="green" />
            <PctSlider label="Renewable Penetration" description="Solar + wind share change" value={renewPct} onChange={setRenewPct} min={-10} max={20} color="green" />

            <button
              onClick={run}
              disabled={loading}
              className="w-full mt-2 py-2.5 px-4 rounded-xl bg-blue-600 text-white font-semibold text-sm hover:bg-blue-500 disabled:opacity-50 transition-colors flex items-center justify-center gap-2"
            >
              <RefreshCw size={14} className={loading ? "animate-spin" : ""} />
              {loading ? "Running..." : "Run Scenario"}
            </button>
          </CardContent>
        </Card>

        {/* Overlay chart + delta cards */}
        <div className="lg:col-span-2 space-y-6">
          {/* Base vs Scenario chart */}
          <Card>
            <CardHeader>
              <CardTitle>Base vs Scenario SMP</CardTitle>
              <CardSubtitle>First 48 periods · RM/MWh</CardSubtitle>
            </CardHeader>
            <CardContent>
              {loading ? (
                <Skeleton className="h-56 w-full" />
              ) : (
                <ResponsiveContainer width="100%" height={220}>
                  <ComposedChart data={overlayData} margin={{ top: 4, right: 8, left: 0, bottom: 0 }}>
                    <defs>
                      <linearGradient id="baseGrad" x1="0" y1="0" x2="0" y2="1">
                        <stop offset="5%" stopColor="#94a3b8" stopOpacity={0.1} />
                        <stop offset="95%" stopColor="#94a3b8" stopOpacity={0} />
                      </linearGradient>
                      <linearGradient id="scenGrad" x1="0" y1="0" x2="0" y2="1">
                        <stop offset="5%" stopColor="#3b82f6" stopOpacity={0.2} />
                        <stop offset="95%" stopColor="#3b82f6" stopOpacity={0} />
                      </linearGradient>
                    </defs>
                    <CartesianGrid strokeDasharray="3 3" stroke="#f1f5f9" />
                    <XAxis dataKey="timestamp" tick={{ fontSize: 9, fill: "#94a3b8" }} axisLine={false} tickLine={false}
                      tickFormatter={(v) => v.slice(11, 16)} interval={7} />
                    <YAxis tick={{ fontSize: 9, fill: "#94a3b8" }} axisLine={false} tickLine={false} width={44} />
                    <Tooltip formatter={(v: number) => [`RM ${v.toFixed(0)}/MWh`]} />
                    <ReferenceLine y={184} stroke="#f59e0b" strokeDasharray="4 3" label={{ value: "Baseline 184", fontSize: 9, fill: "#f59e0b" }} />
                    <Area type="monotone" dataKey="base" stroke="#94a3b8" fill="url(#baseGrad)" strokeWidth={1.5} dot={false} name="Base" />
                    <Area type="monotone" dataKey="scenario" stroke="#3b82f6" fill="url(#scenGrad)" strokeWidth={2} dot={false} name="Scenario" />
                    <Legend iconType="line" iconSize={12} wrapperStyle={{ fontSize: 11 }} />
                  </ComposedChart>
                </ResponsiveContainer>
              )}
            </CardContent>
          </Card>

          {/* Delta cards */}
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
            <DeltaCard label="Avg SMP" base={data?.base.summary.avg_smp} scenario={data?.scenario.summary.avg_smp} />
            <DeltaCard label="On-peak Avg" base={data?.base.summary.on_peak_avg} scenario={data?.scenario.summary.on_peak_avg} />
            <DeltaCard label="Off-peak Avg" base={data?.base.summary.off_peak_avg} scenario={data?.scenario.summary.off_peak_avg} />
            <div className="stat-card text-center">
              <p className="section-label mb-2">SMP Impact</p>
              {data == null ? <Skeleton className="h-6 mx-auto w-20" /> : (
                <>
                  <p className={cn("text-lg font-bold tabular-nums",
                    data.delta.avg_smp_delta > 0 ? "text-red-600" : "text-emerald-600")}>
                    {data.delta.avg_smp_delta > 0 ? "+" : ""}{formatSMP(data.delta.avg_smp_delta)}
                  </p>
                  <p className="text-xs text-slate-400">avg vs base</p>
                  <p className={cn("text-xs font-semibold mt-1",
                    data.delta.avg_smp_delta_pct > 0 ? "text-red-500" : "text-emerald-600")}>
                    {formatPct(data.delta.avg_smp_delta_pct)}
                  </p>
                </>
              )}
            </div>
          </div>

          {/* AI explanation */}
          <Card className="border-blue-100 bg-blue-50/40">
            <CardHeader>
              <div className="flex items-center gap-2">
                <div className="p-1.5 rounded-lg bg-blue-100"><Brain size={14} className="text-blue-600" /></div>
                <CardTitle>AI Scenario Explanation</CardTitle>
              </div>
              <CardSubtitle>GPT-4o on Azure · grounded in model data</CardSubtitle>
            </CardHeader>
            <CardContent>
              {aiLoading ? (
                <div className="space-y-2">
                  <Skeleton className="h-4 w-full" />
                  <Skeleton className="h-4 w-5/6" />
                  <Skeleton className="h-4 w-4/6" />
                </div>
              ) : aiText ? (
                <p className="text-sm text-slate-700 leading-relaxed whitespace-pre-wrap">{aiText}</p>
              ) : (
                <p className="text-sm text-slate-400">Run a scenario to see AI explanation.</p>
              )}
            </CardContent>
          </Card>
        </div>
      </div>
    </div>
  );
}
