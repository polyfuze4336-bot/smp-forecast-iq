"use client";

// ─────────────────────────────────────────────────────────────────────────────
// /cockpit  —  Data Cockpit
// ─────────────────────────────────────────────────────────────────────────────

import { useEffect, useState } from "react";
import {
  Database, CheckCircle2, AlertTriangle, Clock, XCircle,
  RefreshCw, Wifi, WifiOff, BarChart2
} from "lucide-react";
import { Card, CardHeader, CardTitle, CardSubtitle, CardContent } from "@/components/ui/Card";
import { Skeleton } from "@/components/ui/Skeleton";
import {
  AreaChart, Area, XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer,
  BarChart, Bar, PieChart, Pie, Cell, Legend
} from "recharts";
import { getDataStatus, fetchWithMockFallback } from "@/lib/api";
import { MOCK_DATA_STATUS } from "@/lib/mock";
import { formatSMP, timeAgo, formatMYT } from "@/lib/utils";
import { cn } from "@/lib/utils";
import type { DataStatusResponse, DataSource } from "@/types";

// ─── Status helpers ───────────────────────────────────────────────────────────

function statusConfig(s: string): { color: string; bg: string; icon: React.ElementType } {
  if (s === "ok")      return { color: "text-emerald-700", bg: "bg-emerald-100", icon: CheckCircle2 };
  if (s === "warning") return { color: "text-amber-700",   bg: "bg-amber-100",   icon: AlertTriangle };
  return                      { color: "text-red-600",     bg: "bg-red-100",     icon: XCircle };
}

function modeLabel(mode: string): string {
  return mode === "L" ? "Live" : "Synthetic";
}

// ─── Source Row ───────────────────────────────────────────────────────────────

function SourceRow({ source }: { source: DataSource }) {
  const cfg = statusConfig(source.data_quality_status);
  const StatusIcon = cfg.icon;
  return (
    <div className="flex items-start gap-4 py-4 border-b border-slate-100 last:border-0">
      <div className={cn("p-2 rounded-xl flex-shrink-0", cfg.bg)}>
        <StatusIcon size={16} className={cfg.color} />
      </div>
      <div className="flex-1 min-w-0">
        <div className="flex items-center justify-between gap-2 flex-wrap">
          <p className="font-medium text-slate-900 text-sm">{source.name}</p>
          <div className="flex items-center gap-2">
            <span className={cn("inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-xs font-medium border",
              source.ingestion_mode === "L"
                ? "bg-emerald-50 text-emerald-700 border-emerald-200"
                : "bg-amber-50 text-amber-700 border-amber-200"
            )}>
              {source.ingestion_mode === "L" ? <Wifi size={10} /> : <WifiOff size={10} />}
              {modeLabel(source.ingestion_mode)}
            </span>
            <span className="text-xs text-slate-500 flex items-center gap-1">
              <Clock size={10} />
              {source.last_ingested ? timeAgo(source.last_ingested) : "Never"}
            </span>
          </div>
        </div>
        <p className="text-xs text-slate-500 mt-0.5">{source.mode_description}</p>
        <div className="flex items-center gap-3 mt-1.5 text-xs text-slate-400">
          <span>{source.row_count.toLocaleString()} rows</span>
        </div>
        {source.warnings.length > 0 && (
          <ul className="mt-2 space-y-0.5">
            {source.warnings.map((w, i) => (
              <li key={i} className="flex items-start gap-1.5 text-xs text-amber-700">
                <AlertTriangle size={10} className="flex-shrink-0 mt-0.5" />
                {w}
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}

// ─── Mock SMP sparkline data ──────────────────────────────────────────────────

const sparkData = Array.from({ length: 24 }, (_, i) => ({
  hour: `${i.toString().padStart(2, "0")}:00`,
  smp: 140 + Math.sin((i / 24) * Math.PI * 2) * 80 + Math.random() * 30 + (i > 8 && i < 22 ? 60 : 0),
}));

const genMixData = [
  { name: "Gas", value: 42, color: "#3b82f6" },
  { name: "Coal", value: 38, color: "#64748b" },
  { name: "Hydro", value: 15, color: "#06b6d4" },
  { name: "Renewables", value: 5, color: "#22c55e" },
];

// ─── Main ─────────────────────────────────────────────────────────────────────

export default function CockpitPage() {
  const [data, setData] = useState<DataStatusResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [lastRefresh, setLastRefresh] = useState<Date>(new Date());

  const load = () => {
    setLoading(true);
    fetchWithMockFallback(() => getDataStatus(), MOCK_DATA_STATUS).then((d) => {
      setData(d);
      setLoading(false);
      setLastRefresh(new Date());
    });
  };

  useEffect(() => { load(); }, []);

  const summary = data?.data_summary;
  const liveCount = data?.sources.filter((s) => s.ingestion_mode === "L").length ?? 0;
  const warnCount = data?.sources.filter((s) => s.warnings.length > 0).length ?? 0;

  return (
    <div className="max-w-7xl mx-auto px-4 sm:px-6 py-8 space-y-8">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">Data Cockpit</h1>
          <p className="text-slate-500 text-sm mt-1">Malaysia NEM pipeline health · {data?.demo_mode ? "Demo mode" : "Live"}</p>
        </div>
        <button
          onClick={load}
          className="inline-flex items-center gap-2 px-4 py-2 rounded-xl bg-white border border-slate-200 text-slate-600 text-sm font-medium hover:bg-slate-50 transition-colors"
        >
          <RefreshCw size={14} className={loading ? "animate-spin" : ""} />
          Refresh · {lastRefresh.toLocaleTimeString()}
        </button>
      </div>

      {/* Summary stats */}
      <div className="grid grid-cols-2 sm:grid-cols-4 gap-4">
        {[
          { label: "Data Sources", value: data?.sources.length ?? "—", icon: Database, color: "blue" },
          { label: "Live Feeds", value: liveCount, icon: Wifi, color: "green" },
          { label: "Training Rows", value: data?.training_dataset.row_count.toLocaleString() ?? "—", icon: BarChart2, color: "purple" },
          { label: "Warnings", value: warnCount, icon: AlertTriangle, color: warnCount > 0 ? "amber" : "green" },
        ].map(({ label, value, icon: Icon, color }) => (
          <div key={label} className="stat-card">
            <div className="flex items-center justify-between mb-2">
              <span className="section-label">{label}</span>
              <Icon size={16} className={
                color === "blue" ? "text-blue-500"
                : color === "green" ? "text-emerald-500"
                : color === "purple" ? "text-purple-500"
                : "text-amber-500"
              } />
            </div>
            {loading ? <Skeleton className="h-7 w-16" /> : (
              <p className="text-2xl font-bold text-slate-900">{value}</p>
            )}
          </div>
        ))}
      </div>

      {/* Sources list + SMP chart */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        <Card className="lg:col-span-2">
          <CardHeader>
            <CardTitle>Data Source Health</CardTitle>
            <CardSubtitle>5 sources · {liveCount} live, {(data?.sources.length ?? 0) - liveCount} synthetic</CardSubtitle>
          </CardHeader>
          <CardContent>
            {loading
              ? Array.from({ length: 4 }).map((_, i) => <Skeleton key={i} className="h-14 mb-3" />)
              : data?.sources.map((s) => <SourceRow key={s.name} source={s} />)}
          </CardContent>
        </Card>

        {/* Summary stats card */}
        <Card>
          <CardHeader>
            <CardTitle>Training Dataset Summary</CardTitle>
            <CardSubtitle>6 years · 44 features</CardSubtitle>
          </CardHeader>
          <CardContent className="space-y-4">
            {loading ? (
              Array.from({ length: 4 }).map((_, i) => <Skeleton key={i} className="h-6" />)
            ) : summary ? (
              <>
                {[
                  { label: "Avg SMP", value: formatSMP(summary.avg_smp_rm_per_mwh) + "/MWh" },
                  { label: "On-peak avg", value: formatSMP(summary.on_peak_avg) + "/MWh" },
                  { label: "Off-peak avg", value: formatSMP(summary.off_peak_avg) + "/MWh" },
                  { label: "Peak premium", value: `+${summary.peak_premium_pct.toFixed(1)}%` },
                  { label: "Max SMP ever", value: formatSMP(summary.max_smp_rm_per_mwh) + "/MWh" },
                  { label: "Training rows", value: data?.training_dataset.row_count.toLocaleString() ?? "—" },
                  { label: "Date range", value: `${data!.training_dataset.date_range.start.slice(0,7)} → ${data!.training_dataset.date_range.end.slice(0,7)}` },
                ].map(({ label, value }) => (
                  <div key={label} className="flex justify-between items-center py-1 border-b border-slate-100 last:border-0">
                    <span className="text-sm text-slate-500">{label}</span>
                    <span className="text-sm font-semibold text-slate-900 tabular-nums">{value}</span>
                  </div>
                ))}
              </>
            ) : null}
          </CardContent>
        </Card>
      </div>

      {/* Charts row */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        {/* SMP daily profile */}
        <Card className="lg:col-span-2">
          <CardHeader>
            <CardTitle>Typical SMP Daily Profile</CardTitle>
            <CardSubtitle>Malaysia NEM · weekday · MYT (UTC+8)</CardSubtitle>
          </CardHeader>
          <CardContent className="pt-2">
            <ResponsiveContainer width="100%" height={220}>
              <AreaChart data={sparkData} margin={{ top: 4, right: 4, left: 0, bottom: 0 }}>
                <defs>
                  <linearGradient id="smpGrad2" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="5%" stopColor="#3b82f6" stopOpacity={0.15} />
                    <stop offset="95%" stopColor="#3b82f6" stopOpacity={0} />
                  </linearGradient>
                </defs>
                <CartesianGrid strokeDasharray="3 3" stroke="#f1f5f9" />
                <XAxis dataKey="hour" tick={{ fontSize: 10, fill: "#94a3b8" }} axisLine={false} tickLine={false} interval={3} />
                <YAxis tick={{ fontSize: 10, fill: "#94a3b8" }} axisLine={false} tickLine={false} width={44} />
                <Tooltip formatter={(v: number) => [`RM ${v.toFixed(0)}/MWh`, "SMP"]} />
                <Area type="monotone" dataKey="smp" stroke="#3b82f6" fill="url(#smpGrad2)" strokeWidth={2} dot={false} />
              </AreaChart>
            </ResponsiveContainer>
          </CardContent>
        </Card>

        {/* Generation mix */}
        <Card>
          <CardHeader>
            <CardTitle>Generation Mix</CardTitle>
            <CardSubtitle>Malaysia avg. fuel share</CardSubtitle>
          </CardHeader>
          <CardContent className="flex flex-col items-center pt-4">
            <PieChart width={180} height={180}>
              <Pie data={genMixData} cx={90} cy={90} innerRadius={50} outerRadius={80} paddingAngle={3} dataKey="value">
                {genMixData.map((entry, index) => <Cell key={`cell-${index}`} fill={entry.color} />)}
              </Pie>
            </PieChart>
            <div className="grid grid-cols-2 gap-x-4 gap-y-1 mt-2 w-full">
              {genMixData.map((d) => (
                <div key={d.name} className="flex items-center gap-1.5 text-xs text-slate-600">
                  <span className="h-2.5 w-2.5 rounded-sm flex-shrink-0" style={{ backgroundColor: d.color }} />
                  {d.name} {d.value}%
                </div>
              ))}
            </div>
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
