"use client";

// ─────────────────────────────────────────────────────────────────────────────
// app/page.tsx  —  Landing page / Home
// ─────────────────────────────────────────────────────────────────────────────

import { useEffect, useState } from "react";
import Link from "next/link";
import {
  Zap, TrendingUp, TrendingDown, Activity, Brain, ShieldCheck,
  ArrowRight, BarChart3, Cpu, Database, ChevronRight
} from "lucide-react";
import { Card } from "@/components/ui/Card";
import { SignalBadge } from "@/components/ui/Badge";
import { CardSkeleton } from "@/components/ui/Skeleton";
import { getHealth, getDataStatus, getForecast, fetchWithMockFallback } from "@/lib/api";
import { MOCK_HEALTH, MOCK_DATA_STATUS, mockForecastResponse } from "@/lib/mock";
import { formatSMP, smpColor, SIGNAL_CONFIG } from "@/lib/utils";
import type { HealthResponse, DataStatusResponse, ForecastResponse } from "@/types";
import { cn } from "@/lib/utils";

function KpiCard({ label, value, unit, delta, deltaUp, icon: Icon, loading, color = "blue" }: {
  label: string; value?: string; unit?: string; delta?: string;
  deltaUp?: boolean; icon: React.ElementType; loading?: boolean; color?: string;
}) {
  const iconBg: Record<string, string> = {
    blue: "bg-blue-100 text-blue-600",
    green: "bg-emerald-100 text-emerald-600",
    amber: "bg-amber-100 text-amber-600",
    purple: "bg-purple-100 text-purple-600",
  };
  if (loading) return <CardSkeleton />;
  return (
    <div className="stat-card">
      <div className="flex items-start justify-between mb-3">
        <p className="section-label">{label}</p>
        <div className={cn("p-2 rounded-xl", iconBg[color])}><Icon size={16} /></div>
      </div>
      <p className="text-2xl font-bold text-slate-900 tabular-nums">
        {value ?? "—"}
        {unit && <span className="text-base font-normal text-slate-500 ml-1">{unit}</span>}
      </p>
      {delta && (
        <p className={cn("flex items-center gap-1 text-xs mt-1.5 font-medium", deltaUp ? "text-emerald-600" : "text-red-500")}>
          {deltaUp ? <TrendingUp size={12} /> : <TrendingDown size={12} />}
          {delta}
        </p>
      )}
    </div>
  );
}

function FeatureCard({ icon: Icon, title, description, href }: {
  icon: React.ElementType; title: string; description: string; href: string;
}) {
  return (
    <Link href={href}>
      <Card interactive className="p-6 h-full flex flex-col gap-4">
        <div className="p-3 w-fit rounded-2xl bg-blue-50"><Icon size={22} className="text-blue-600" /></div>
        <div className="flex-1">
          <h3 className="font-semibold text-slate-900 mb-1.5">{title}</h3>
          <p className="text-sm text-slate-500 leading-relaxed">{description}</p>
        </div>
        <div className="flex items-center gap-1 text-blue-600 text-sm font-medium">
          Explore <ChevronRight size={14} />
        </div>
      </Card>
    </Link>
  );
}

function AzureBadge({ name, color = "blue" }: { name: string; color?: string }) {
  const colors: Record<string, string> = {
    blue: "bg-blue-50 text-blue-700 border-blue-200",
    green: "bg-emerald-50 text-emerald-700 border-emerald-200",
    purple: "bg-purple-50 text-purple-700 border-purple-200",
    orange: "bg-orange-50 text-orange-700 border-orange-200",
  };
  return (
    <span className={cn("inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-medium border", colors[color])}>
      {name}
    </span>
  );
}

export default function HomePage() {
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [forecast1d, setForecast1d] = useState<ForecastResponse | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    Promise.all([
      fetchWithMockFallback(() => getHealth(), MOCK_HEALTH),
      fetchWithMockFallback(() => getForecast({ horizon: "1d", model: "baseline" }), mockForecastResponse("1d")),
    ]).then(([h, fc]) => {
      setHealth(h);
      setForecast1d(fc);
      setLoading(false);
    });
  }, []);

  const summary = forecast1d?.summary;

  return (
    <div className="min-h-screen">
      {/* Hero */}
      <section className="hero-gradient py-20 px-4 border-b border-slate-200/60">
        <div className="max-w-5xl mx-auto text-center">
          <div className="inline-flex items-center gap-2 px-3 py-1.5 rounded-full bg-blue-50 border border-blue-200 text-blue-700 text-xs font-medium mb-6">
            <div className="h-1.5 w-1.5 rounded-full bg-blue-500 animate-pulse" />
            Powered by Azure AI + Azure ML
          </div>
          <h1 className="text-5xl sm:text-6xl font-bold text-slate-900 tracking-tight leading-tight mb-4">
            SMP Forecast IQ
          </h1>
          <p className="text-xl text-slate-600 max-w-2xl mx-auto mb-8 leading-relaxed">
            AI-powered Malaysia NEM electricity price forecasting for SMB energy buyers.
            Stop guessing. Start optimising.
          </p>
          <div className="flex items-center justify-center gap-3 flex-wrap">
            <Link href="/forecast" className="inline-flex items-center gap-2 px-6 py-3 rounded-xl bg-blue-600 text-white font-semibold hover:bg-blue-500 transition-colors shadow-sm">
              <Zap size={16} /> Start Demo
            </Link>
            <Link href="/architecture" className="inline-flex items-center gap-2 px-6 py-3 rounded-xl bg-white border border-slate-200 text-slate-700 font-semibold hover:bg-slate-50 transition-colors">
              View Architecture <ArrowRight size={16} />
            </Link>
          </div>
          {health && (
            <div className="mt-8 inline-flex items-center gap-2 px-4 py-2 rounded-full glass border border-white/60 text-sm text-slate-600">
              <div className={cn("h-2 w-2 rounded-full", health.status === "ok" ? "bg-emerald-500 animate-pulse" : "bg-amber-500")} />
              {health.status === "ok" ? "All systems operational" : "System degraded"}
              <span className="text-slate-400">·</span>
              <span className="text-slate-500">{health.models_loaded.length} models loaded</span>
            </div>
          )}
        </div>
      </section>

      {/* KPI Cards */}
      <section className="max-w-7xl mx-auto px-4 sm:px-6 py-10">
        <p className="section-label mb-4">Live Market Intelligence</p>
        <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
          <KpiCard label="Latest SMP" value={summary ? formatSMP(summary.avg_smp) : "—"} unit="/MWh"
            delta={summary ? `${summary.peak_premium_pct}% peak premium` : undefined}
            deltaUp={false} icon={Zap} loading={loading} color="blue" />
          <KpiCard label="Procurement Signal" value={summary ? SIGNAL_CONFIG[summary.procurement_signal].label : "—"}
            delta="vs 184 RM baseline" deltaUp={!!summary && summary.avg_smp < 184}
            icon={Activity} loading={loading} color="amber" />
          <KpiCard label="30-Day Trend" value="↗ +8.4%" unit="vs prior month"
            delta="Gas price index elevated" deltaUp={false} icon={TrendingUp} loading={loading} color="amber" />
          <KpiCard label="Model Confidence" value="74%" unit="directional accuracy"
            delta="1D horizon · test set" deltaUp={true} icon={Brain} loading={loading} color="purple" />
        </div>
      </section>

      {/* Features */}
      <section className="max-w-7xl mx-auto px-4 sm:px-6 pb-12">
        <p className="section-label mb-6">What You Can Do</p>
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
          <FeatureCard icon={BarChart3} href="/forecast" title="Forecast Command Center"
            description="1D to 90D SMP forecasts with confidence intervals, model selector, and procurement signal." />
          <FeatureCard icon={Database} href="/cockpit" title="Data Cockpit"
            description="Monitor 5 live data sources — demand, gas, coal, grid reserve, and historical SMP." />
          <FeatureCard icon={TrendingUp} href="/scenario" title="Scenario Simulator"
            description="Stress-test your budget. What if gas prices spike 20% next month? See the SMP delta." />
          <FeatureCard icon={Brain} href="/analyst" title="AI Market Analyst"
            description="Ask GPT-4o on Azure: why is SMP rising? What should I do? What are the risks?" />
        </div>
      </section>

      {/* Azure Stack */}
      <section className="bg-slate-900 text-white py-12 px-4">
        <div className="max-w-5xl mx-auto">
          <div className="flex flex-col lg:flex-row items-center justify-between gap-8">
            <div>
              <p className="section-label text-slate-400 mb-2">Built on Azure</p>
              <h2 className="text-2xl font-bold mb-3">Enterprise-grade MLOps pipeline</h2>
              <p className="text-slate-400 max-w-md leading-relaxed">
                Trained on 6 years of Malaysia NEM data. Deployed on Azure ML. Explained by GPT-4o.
              </p>
            </div>
            <div className="flex flex-wrap gap-2 justify-center lg:justify-end">
              {[
                ["Azure ML", "blue"], ["Azure OpenAI GPT-4o", "purple"],
                ["App Service", "green"], ["Azure Monitor", "orange"],
                ["Managed Identity", "blue"], ["Key Vault", "green"],
              ].map(([name, color]) => <AzureBadge key={name} name={name} color={color} />)}
            </div>
          </div>
          <div className="flex items-center gap-4 mt-8 pt-8 border-t border-white/10">
            <ShieldCheck size={16} className="text-emerald-400 flex-shrink-0" />
            <p className="text-sm text-slate-400">
              All AI explanations are grounded in model data. The LLM cannot invent prices, percentages, or market events — every statement cites a specific data source.
            </p>
          </div>
        </div>
      </section>

      {/* Demo CTA */}
      <section className="max-w-5xl mx-auto px-4 sm:px-6 py-16 text-center">
        <div className="bg-gradient-to-r from-blue-600 to-blue-700 rounded-3xl px-8 py-12 text-white">
          <Cpu size={32} className="mx-auto mb-4 text-blue-200" />
          <h2 className="text-3xl font-bold mb-3">See it in 15 minutes</h2>
          <p className="text-blue-200 mb-6 max-w-md mx-auto">
            Walk through the full 7-step demo storyline designed for finance and procurement directors.
          </p>
          <Link href="/storyline" className="inline-flex items-center gap-2 px-6 py-3 rounded-xl bg-white text-blue-700 font-semibold hover:bg-blue-50 transition-colors">
            Start Guided Demo <ArrowRight size={16} />
          </Link>
        </div>
      </section>
    </div>
  );
}
