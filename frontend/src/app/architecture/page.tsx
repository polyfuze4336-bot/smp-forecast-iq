"use client";

// ─────────────────────────────────────────────────────────────────────────────
// /architecture  —  Solution Architecture (mirrors docs/architecture.md)
// ─────────────────────────────────────────────────────────────────────────────

import { useState } from "react";
import {
  ShieldCheck, ArrowDown, Database, Cpu, Brain, Globe, Lock,
  Monitor, AlertTriangle, RefreshCw, Activity, BarChart2, CheckCircle2,
  XCircle, GitBranch
} from "lucide-react";
import { Card, CardHeader, CardTitle, CardSubtitle, CardContent } from "@/components/ui/Card";
import { cn } from "@/lib/utils";

// ─── Primitives ───────────────────────────────────────────────────────────────

type ColorKey = "blue" | "green" | "purple" | "orange" | "slate" | "red" | "teal";

const COLOR_MAP: Record<ColorKey, {
  border: string; bg: string; iconBg: string; iconText: string; title: string;
  layerBorder: string; layerBg: string; tag: string;
}> = {
  blue:   { border:"border-blue-200",   bg:"bg-blue-50",   iconBg:"bg-blue-600",   iconText:"text-white", title:"text-blue-900",   layerBorder:"border-blue-200",   layerBg:"bg-blue-50/30",   tag:"border-blue-300 text-blue-700 bg-blue-100" },
  green:  { border:"border-emerald-200",bg:"bg-emerald-50",iconBg:"bg-emerald-600",iconText:"text-white", title:"text-emerald-900",layerBorder:"border-emerald-200",layerBg:"bg-emerald-50/30",tag:"border-emerald-300 text-emerald-700 bg-emerald-100" },
  purple: { border:"border-purple-200", bg:"bg-purple-50", iconBg:"bg-purple-600", iconText:"text-white", title:"text-purple-900", layerBorder:"border-purple-200", layerBg:"bg-purple-50/30", tag:"border-purple-300 text-purple-700 bg-purple-100" },
  orange: { border:"border-orange-200", bg:"bg-orange-50", iconBg:"bg-orange-500", iconText:"text-white", title:"text-orange-900", layerBorder:"border-orange-200", layerBg:"bg-orange-50/30", tag:"border-orange-300 text-orange-700 bg-orange-100" },
  slate:  { border:"border-slate-200",  bg:"bg-slate-50",  iconBg:"bg-slate-600",  iconText:"text-white", title:"text-slate-900",  layerBorder:"border-slate-200",  layerBg:"bg-slate-50/30",  tag:"border-slate-300 text-slate-600 bg-slate-100" },
  red:    { border:"border-red-200",    bg:"bg-red-50",    iconBg:"bg-red-500",    iconText:"text-white", title:"text-red-900",   layerBorder:"border-red-200",   layerBg:"bg-red-50/20",   tag:"border-red-300 text-red-700 bg-red-50" },
  teal:   { border:"border-teal-200",   bg:"bg-teal-50",   iconBg:"bg-teal-600",   iconText:"text-white", title:"text-teal-900",  layerBorder:"border-teal-200",  layerBg:"bg-teal-50/30",  tag:"border-teal-300 text-teal-700 bg-teal-100" },
};

function SvcBox({ name, desc, icon: Icon, color = "blue", badge }: {
  name: string; desc: string; icon: React.ElementType; color?: ColorKey; badge?: string;
}) {
  const c = COLOR_MAP[color];
  return (
    <div className={cn("rounded-2xl border p-3.5 flex flex-col gap-2 min-w-[156px] max-w-[200px]", c.border, c.bg)}>
      <div className="flex items-center justify-between">
        <div className={cn("p-1.5 rounded-xl", c.iconBg)}><Icon size={13} className={c.iconText} /></div>
        {badge && <span className="text-[9px] font-bold uppercase tracking-wide text-slate-400">{badge}</span>}
      </div>
      <p className={cn("text-[11px] font-bold leading-tight", c.title)}>{name}</p>
      <p className="text-[10px] text-slate-500 leading-snug">{desc}</p>
    </div>
  );
}

function Connector({ label }: { label: string }) {
  return (
    <div className="flex flex-col items-center py-0.5 gap-0.5">
      <ArrowDown size={14} className="text-slate-400" />
      <span className="text-[10px] text-slate-400 font-medium">{label}</span>
    </div>
  );
}

function Layer({ title, color = "slate", children }: { title: string; color?: ColorKey; children: React.ReactNode }) {
  const c = COLOR_MAP[color];
  return (
    <div className={cn("rounded-2xl border-2 border-dashed p-5", c.layerBorder, c.layerBg)}>
      <span className={cn("inline-flex text-[10px] font-bold uppercase tracking-wider px-2.5 py-0.5 rounded-full border mb-4", c.tag)}>
        {title}
      </span>
      {children}
    </div>
  );
}

function FlowSvgArrow() {
  return <div className="flex justify-center"><div className="w-0.5 h-4 bg-slate-300 rounded-full" /></div>;
}

// ─── Shared table primitive ───────────────────────────────────────────────────

function DataTable({ headers, rows }: { headers: string[]; rows: string[][] }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm border-collapse">
        <thead>
          <tr className="border-b-2 border-slate-200">
            {headers.map((h) => (
              <th key={h} className="text-left py-2.5 px-3 text-xs font-semibold text-slate-500 uppercase tracking-wide">
                {h}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, i) => (
            <tr key={i} className={cn("border-b border-slate-100", i % 2 === 0 ? "bg-white" : "bg-slate-50/50")}>
              {row.map((cell, j) => (
                <td key={j} className={cn("py-2.5 px-3 text-slate-700 text-sm leading-snug", j === 0 && "font-medium")}>
                  {cell}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

// ─── Tab content components ───────────────────────────────────────────────────

function TabFlow() {
  return (
    <div className="space-y-3">
      {/* End-to-end flow */}
      <Layer title="Public Data Sources" color="orange">
        <div className="flex flex-wrap gap-3">
          <SvcBox name="Malaysia NEM SMP" desc="ST / MEDC · half-hourly" icon={Activity} color="orange" badge="primary" />
          <SvcBox name="Gas Price Index" desc="JKM LNG benchmark · daily" icon={Database} color="orange" badge="daily" />
          <SvcBox name="Coal Price Feed" desc="Newcastle benchmark · daily" icon={Database} color="orange" badge="daily" />
          <SvcBox name="Grid Reserve Margin" desc="ST outage registry · hourly" icon={Monitor} color="orange" badge="hourly" />
          <SvcBox name="System Demand" desc="ST half-hourly load data" icon={Activity} color="orange" badge="30min" />
        </div>
      </Layer>

      <Connector label="Fabric Data Pipeline / Python ingestion — validated · retry-on-fail" />

      <Layer title="Fabric Lakehouse  /  ADLS Gen2" color="green">
        <div className="flex flex-wrap gap-3 mb-3">
          <SvcBox name="Bronze Layer" desc="Raw ingest · schema validated · immutable" icon={Database} color="slate" badge="raw" />
          <SvcBox name="Silver Layer" desc="Cleaned · resampled · gaps interpolated" icon={Database} color="green" badge="clean" />
          <SvcBox name="Gold Layer — Curated Feature Table" desc="44 features · 30-min intervals · ready for ML" icon={Database} color="green" badge="gold" />
          <SvcBox name="Azure Key Vault" desc="API keys · endpoint URIs · connection strings" icon={Lock} color="slate" />
        </div>
        <div className="flex items-center gap-2 mt-1 p-2.5 bg-amber-50 rounded-xl border border-amber-200">
          <AlertTriangle size={12} className="text-amber-500 flex-shrink-0" />
          <span className="text-[10px] text-amber-700">Data quality gate at each layer — see Data Quality tab for checks</span>
        </div>
      </Layer>

      <Connector label="Azure ML Pipeline — scheduled weekly · lineage tracked" />

      <Layer title="Azure Machine Learning" color="blue">
        <div className="flex flex-wrap gap-3">
          <SvcBox name="Training Pipeline" desc="XGBoost · 44 features · TimeSeriesSplit CV" icon={Cpu} color="blue" badge="scheduled" />
          <SvcBox name="Experiment Tracking" desc="MLflow · metrics · artifacts · lineage" icon={BarChart2} color="blue" />
          <SvcBox name="Model Registry" desc="Versioned · staged · approval gate" icon={GitBranch} color="blue" badge="registry" />
          <SvcBox name="Managed Online Endpoint" desc="Real-time inference · 4 horizons · blue/green" icon={Cpu} color="blue" badge="online" />
          <SvcBox name="Model Monitor" desc="Data drift · accuracy drift · weekly alerts" icon={Monitor} color="blue" badge="monitor" />
        </div>
      </Layer>

      <Connector label="HTTPS / Managed Identity auth" />

      <Layer title="FastAPI Backend  ·  Azure App Service" color="purple">
        <div className="flex flex-wrap gap-3">
          <SvcBox name="FastAPI App" desc="9 REST endpoints · Python 3.11 · async" icon={Cpu} color="purple" />
          <SvcBox name="Azure OpenAI GPT-4o" desc="AI explanation layer · grounded · no hallucination" icon={Brain} color="purple" />
          <SvcBox name="Managed Identity" desc="Passwordless auth to all Azure resources" icon={ShieldCheck} color="slate" />
          <SvcBox name="In-Process Fallback" desc="joblib model · activates if endpoint unavailable" icon={RefreshCw} color="slate" badge="fallback" />
        </div>
      </Layer>

      <Connector label="HTTPS REST · JSON" />

      <Layer title="Next.js 14 Frontend  ·  Azure Static Web Apps" color="teal">
        <div className="flex flex-wrap gap-3">
          <SvcBox name="/ Landing" desc="KPI cards · procurement signal · Azure stack" icon={Globe} color="teal" />
          <SvcBox name="/cockpit" desc="Data source health · ingestion status" icon={Monitor} color="teal" />
          <SvcBox name="/forecast" desc="SMP chart · CI bands · horizon selector" icon={BarChart2} color="teal" />
          <SvcBox name="/scenario" desc="Scenario sliders · delta cards · AI explain" icon={Activity} color="teal" />
          <SvcBox name="/analyst" desc="GPT-4o chat · grounded Q&A" icon={Brain} color="teal" />
          <SvcBox name="Azure Static Web Apps" desc="CDN · custom domain · managed cert" icon={Globe} color="green" badge="cdn" />
        </div>
      </Layer>

      <Connector label="Azure Monitor / App Insights — see Monitoring tab" />

      <Layer title="Observability  ·  Security  ·  CI/CD" color="red">
        <div className="flex flex-wrap gap-3">
          <SvcBox name="Application Insights" desc="Request tracing · latency · exceptions" icon={Monitor} color="slate" />
          <SvcBox name="Log Analytics" desc="Centralised logs · KQL queries · alerts" icon={BarChart2} color="slate" />
          <SvcBox name="Microsoft Entra ID" desc="OAuth 2.0 · RBAC · MFA" icon={ShieldCheck} color="red" />
          <SvcBox name="GitHub Actions" desc="CI/CD · lint · build · deploy" icon={Cpu} color="slate" />
        </div>
      </Layer>

      <div className="flex items-center gap-3 mt-2 p-4 bg-slate-900 rounded-2xl">
        <ShieldCheck size={14} className="text-emerald-400 flex-shrink-0" />
        <p className="text-xs text-slate-300 leading-relaxed">
          All service-to-service calls use Managed Identity. No API keys or connection strings in source code or environment variables. All secrets in Azure Key Vault. All communication TLS 1.2+.
        </p>
      </div>
    </div>
  );
}

function TabSecurity() {
  return (
    <div className="space-y-6">
      {/* Managed Identity table */}
      <Card>
        <CardHeader>
          <CardTitle>Managed Identity — Zero Secrets in Code</CardTitle>
          <CardSubtitle>System-Assigned Managed Identity on App Service authenticates to all Azure resources</CardSubtitle>
        </CardHeader>
        <CardContent>
          <DataTable
            headers={["Resource Accessed", "Auth Method", "Role Assigned"]}
            rows={[
              ["Azure ML Managed Online Endpoint", "Managed Identity", "AzureML Data Scientist"],
              ["Azure OpenAI GPT-4o", "Managed Identity", "Cognitive Services OpenAI User"],
              ["Azure Key Vault", "Managed Identity", "Key Vault Secrets User"],
              ["ADLS Gen2 / Fabric Lakehouse", "Managed Identity", "Storage Blob Data Reader"],
              ["Application Insights", "Managed Identity", "Monitoring Metrics Publisher"],
            ]}
          />
        </CardContent>
      </Card>

      {/* Key Vault */}
      <Card>
        <CardHeader>
          <CardTitle>Azure Key Vault — Secret Hierarchy</CardTitle>
          <CardSubtitle>Secrets retrieved at runtime · get + list only · rotation policy enabled</CardSubtitle>
        </CardHeader>
        <CardContent>
          <div className="bg-slate-900 rounded-xl p-4 font-mono text-xs text-slate-300 leading-relaxed">
            <p className="text-emerald-400 mb-2">App Service (Managed Identity)</p>
            <p className="pl-4">└── GET secretUri → Key Vault</p>
            <p className="pl-8 text-blue-300">├── ST_API_KEY          <span className="text-slate-500">// Suruhanjaya Tenaga</span></p>
            <p className="pl-8 text-blue-300">├── JKM_API_KEY         <span className="text-slate-500">// LNG price feed</span></p>
            <p className="pl-8 text-blue-300">├── OPENAI_ENDPOINT     <span className="text-slate-500">// Azure OpenAI resource URI</span></p>
            <p className="pl-8 text-blue-300">└── ML_ENDPOINT_URI     <span className="text-slate-500">// Azure ML scoring URI</span></p>
          </div>
          <p className="text-xs text-slate-500 mt-3">No write access from application code. Secrets rotated via Key Vault rotation policy. Access logged to Log Analytics.</p>
        </CardContent>
      </Card>

      {/* RBAC */}
      <Card>
        <CardHeader>
          <CardTitle>Microsoft Entra ID — RBAC Roles</CardTitle>
          <CardSubtitle>Three roles mapped to business functions</CardSubtitle>
        </CardHeader>
        <CardContent>
          <DataTable
            headers={["Role", "Access", "Typical User"]}
            rows={[
              ["SMP-Admin", "Full platform · model management · user management", "Platform engineer"],
              ["SMP-Analyst", "Forecast · Scenario · AI Analyst · Drivers", "Procurement / Finance analyst"],
              ["SMP-Viewer", "Dashboard read-only — no scenario, no AI chat", "Operations / executive viewer"],
            ]}
          />
          <div className="mt-4 grid grid-cols-1 sm:grid-cols-2 gap-3">
            {[
              { icon: ShieldCheck, color: "text-emerald-600", bg: "bg-emerald-50 border-emerald-200", text: "HTTPS-only. TLS 1.2 minimum. HSTS enabled on all endpoints." },
              { icon: Lock,        color: "text-blue-600",    bg: "bg-blue-50 border-blue-200",       text: "Azure ML Endpoint: private endpoint option for production. IP allowlist in POC." },
            ].map(({ icon: Icon, color, bg, text }, i) => (
              <div key={i} className={cn("flex items-start gap-2.5 p-3.5 rounded-xl border text-xs text-slate-700 leading-relaxed", bg)}>
                <Icon size={13} className={cn("mt-0.5 flex-shrink-0", color)} />
                {text}
              </div>
            ))}
          </div>
        </CardContent>
      </Card>
    </div>
  );
}

function TabMonitoring() {
  return (
    <div className="space-y-6">
      {/* App Insights */}
      <Card>
        <CardHeader>
          <CardTitle>Application Insights — Telemetry</CardTitle>
          <CardSubtitle>Every FastAPI request instrumented · custom metrics + events</CardSubtitle>
        </CardHeader>
        <CardContent>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 mb-5">
            {[
              { label: "Requests", detail: "Latency · status code · path · dependency calls per request" },
              { label: "Exceptions", detail: "Full stack trace with request context · error rate trending" },
              { label: "Custom Metrics", detail: "Inference latency · OpenAI token usage · mock vs live ratio" },
              { label: "Custom Events", detail: "forecast_request · scenario_request · ai_explain · fallback_activated" },
            ].map(({ label, detail }) => (
              <div key={label} className="p-3.5 bg-slate-50 rounded-xl border border-slate-100">
                <p className="text-xs font-bold text-slate-700 mb-1">{label}</p>
                <p className="text-xs text-slate-500 leading-snug">{detail}</p>
              </div>
            ))}
          </div>

          <p className="text-xs font-semibold text-slate-500 uppercase tracking-wider mb-3">Alert Rules</p>
          <DataTable
            headers={["Alert", "Threshold", "Action"]}
            rows={[
              ["Request failure rate", "> 5% over 5 min", "Email + Teams webhook"],
              ["P95 latency", "> 3 000 ms", "Email notification"],
              ["Forecast endpoint 5xx", "Any occurrence", "PagerDuty (production)"],
              ["ML endpoint unavailable", "2 consecutive failures", "Activate in-process fallback"],
            ]}
          />
        </CardContent>
      </Card>

      {/* Log Analytics KQL */}
      <Card>
        <CardHeader>
          <CardTitle>Log Analytics Workspace — KQL Samples</CardTitle>
          <CardSubtitle>All App Service, Azure ML, and Key Vault logs centralised</CardSubtitle>
        </CardHeader>
        <CardContent className="space-y-4">
          {[
            {
              title: "Forecast endpoint latency trend",
              code: `requests\n| where name contains "/forecast"\n| summarize p50=percentile(duration, 50),\n            p95=percentile(duration, 95)\n    by bin(timestamp, 5m)\n| render timechart`,
            },
            {
              title: "Fallback activation events",
              code: `customEvents\n| where name == "fallback_activated"\n| extend source = tostring(customDimensions["source"])\n| summarize count() by source, bin(timestamp, 1h)`,
            },
            {
              title: "Azure OpenAI token spend",
              code: `customMetrics\n| where name == "openai_tokens_used"\n| summarize total=sum(value) by bin(timestamp, 1d)`,
            },
          ].map(({ title, code }) => (
            <div key={title}>
              <p className="text-xs font-semibold text-slate-500 mb-1.5">{title}</p>
              <div className="bg-slate-900 rounded-xl px-4 py-3">
                <pre className="text-xs text-emerald-400 font-mono whitespace-pre-wrap leading-relaxed">{code}</pre>
              </div>
            </div>
          ))}
        </CardContent>
      </Card>

      {/* Model monitoring */}
      <Card>
        <CardHeader>
          <CardTitle>Azure ML Model Monitor</CardTitle>
          <CardSubtitle>Weekly run · reference dataset = training split</CardSubtitle>
        </CardHeader>
        <CardContent>
          <DataTable
            headers={["Check", "Metric", "Alert Threshold"]}
            rows={[
              ["Data drift", "Jensen-Shannon divergence on all 44 input features", "JS > 0.1 on any top-10 feature"],
              ["Prediction drift", "Distribution shift on SMP output", "KS test p-value < 0.05"],
              ["Data quality", "Null rate · out-of-range values · schema violations", "Null rate > 1% on any feature"],
            ]}
          />
          <p className="text-xs text-slate-500 mt-3">Alert triggers automated retraining pipeline. New model requires MAPE improvement over current production model to be promoted.</p>
        </CardContent>
      </Card>
    </div>
  );
}

function TabModelLifecycle() {
  const stages = [
    { label: "Data Ingestion", detail: "Weekly · Fabric pipeline · Bronze → Silver → Gold", color: "orange", icon: Database },
    { label: "Feature Engineering", detail: "44 features · lag · Fourier · rolling stats · peak hour flag", color: "orange", icon: Activity },
    { label: "Azure ML Training Job", detail: "XGBoost · TimeSeriesSplit 5-fold CV · MAE, RMSE, MAPE, directional acc.", color: "blue", icon: Cpu },
    { label: "Model Registry", detail: "Versioned · tagged with horizon/MAPE/date · Staging → Production stages", color: "blue", icon: GitBranch },
    { label: "Approval Gate", detail: "MAPE of candidate < MAPE of current prod. Automated check, manual override.", color: "purple", icon: CheckCircle2 },
    { label: "Blue/Green Deployment", detail: "10% traffic to new version · 24h A/B · auto-promote or auto-rollback", color: "purple", icon: RefreshCw },
    { label: "Managed Online Endpoint", detail: "Live inference · all 4 horizons · < 200 ms p95 target", color: "green", icon: Globe },
    { label: "Model Monitor → Drift detected?", detail: "Weekly drift check. If JS divergence > 0.1 → trigger retraining pipeline", color: "red", icon: Monitor },
  ] as const;

  return (
    <div className="space-y-6">
      {/* Stage flow */}
      <Card>
        <CardHeader>
          <CardTitle>Model Lifecycle Pipeline</CardTitle>
          <CardSubtitle>End-to-end from data to live endpoint · automated with Azure ML</CardSubtitle>
        </CardHeader>
        <CardContent>
          <div className="flex flex-col gap-0">
            {stages.map((s, i) => {
              const c = COLOR_MAP[s.color as ColorKey];
              const Icon = s.icon;
              return (
                <div key={s.label} className="flex gap-3">
                  {/* Spine */}
                  <div className="flex flex-col items-center">
                    <div className={cn("h-8 w-8 rounded-full flex items-center justify-center text-xs font-bold flex-shrink-0 border-2", c.border, c.bg)}>
                      <Icon size={12} className={c.title} />
                    </div>
                    {i < stages.length - 1 && <div className="w-0.5 flex-1 min-h-[20px] bg-slate-200 my-0.5" />}
                  </div>
                  {/* Content */}
                  <div className="pb-4 pt-1 flex-1 min-w-0">
                    <p className="text-sm font-semibold text-slate-900">{s.label}</p>
                    <p className="text-xs text-slate-500 leading-relaxed">{s.detail}</p>
                  </div>
                </div>
              );
            })}
          </div>
        </CardContent>
      </Card>

      {/* Model metadata */}
      <Card>
        <CardHeader>
          <CardTitle>Model Specification</CardTitle>
        </CardHeader>
        <CardContent>
          <DataTable
            headers={["Property", "Value"]}
            rows={[
              ["Algorithm", "XGBoost 2.x via scikit-learn Pipeline"],
              ["Serialisation format", "MLflow model format (mlmodel + artifacts)"],
              ["Registry", "Azure ML Model Registry"],
              ["Horizons supported", "1D · 7D · 30D · 90D (separate model per horizon)"],
              ["Feature count", "44 (lag, Fourier, rolling stats, calendar, fuel price)"],
              ["Training data", "Malaysia NEM 2018–2024 · 105,120 rows · 30-min resolution"],
              ["Deployment target", "Azure ML Managed Online Endpoint (4 vCPU, 8 GB)"],
              ["Fallback", "joblib model loaded in-process · < 50 ms latency"],
            ]}
          />
        </CardContent>
      </Card>
    </div>
  );
}

function TabDataQuality() {
  return (
    <div className="space-y-6">
      {/* Layer checks */}
      {[
        {
          title: "Bronze Layer — Raw Ingest Checks",
          subtitle: "Runs on every file arrival",
          rows: [
            ["Schema validation (column names + types)", "Reject file, alert, keep previous"],
            ["Row count > 0", "Reject, alert"],
            ["Timestamp monotonicity", "Log warning, attempt repair"],
            ["No all-null columns", "Reject, alert"],
          ],
        },
        {
          title: "Silver Layer — Cleaned Data Checks",
          subtitle: "Runs after resampling + cleaning",
          rows: [
            ["SMP range: 0–1 800 RM/MWh", "Clip with warning, flag row"],
            ["Demand range: 5 000–30 000 MW", "Clip with warning"],
            ["Max gap between timestamps < 2 hours", "Interpolate + flag rows"],
            ["Duplicate timestamps", "De-duplicate, keep last value"],
          ],
        },
        {
          title: "Gold Layer — Feature Table Checks",
          subtitle: "Runs before training pipeline",
          rows: [
            ["All 44 features present", "Block training, alert"],
            ["No nulls in top-10 features", "Impute median, flag"],
            ["Date range covers minimum 365 days", "Block training"],
            ["Feature correlation matrix stable vs reference", "Log drift warning"],
          ],
        },
      ].map(({ title, subtitle, rows }) => (
        <Card key={title}>
          <CardHeader>
            <CardTitle>{title}</CardTitle>
            <CardSubtitle>{subtitle}</CardSubtitle>
          </CardHeader>
          <CardContent>
            <DataTable headers={["Check", "Action on Failure"]} rows={rows} />
          </CardContent>
        </Card>
      ))}

      {/* Fallback mode */}
      <Card className="border-amber-200 bg-amber-50/30">
        <CardHeader>
          <CardTitle>Fallback Mode — Synthetic Data Generator</CardTitle>
          <CardSubtitle>Activates when public data sources are unavailable</CardSubtitle>
        </CardHeader>
        <CardContent className="space-y-4">
          <div className="bg-slate-900 rounded-xl p-4 font-mono text-xs text-slate-300 leading-relaxed">
            <p className="text-amber-400">Source unreachable?</p>
            <p className="pl-4">└── Retry 3×, exponential backoff</p>
            <p className="pl-4">└── Use cached last-known-good data (up to 48h stale)</p>
            <p className="pl-4">└── Cache expired → <span className="text-emerald-400">SYNTHETIC FALLBACK activated</span></p>
            <p className="pl-8 text-slate-400">· Statistical generator: historical mean/std per 30-min slot</p>
            <p className="pl-8 text-slate-400">· Weekday / weekend seasonality preserved</p>
            <p className="pl-8 text-slate-400">· ingestion_mode = "S" flagged on all outputs</p>
            <p className="pl-8 text-slate-400">· warnings[] array populated in API response</p>
          </div>

          <DataTable
            headers={["Source", "Max Stale Cache", "Synthetic Fallback"]}
            rows={[
              ["Malaysia NEM SMP", "48 hours", "✅ Statistical generator (historical NEM pattern)"],
              ["System demand", "24 hours", "✅ Historical half-hourly pattern + noise"],
              ["Gas price index", "72 hours", "✅ Last known value + random walk"],
              ["Coal price", "72 hours", "✅ Last known value + random walk"],
              ["Grid reserve margin", "6 hours", "✅ Historical mean per hour-of-day"],
            ]}
          />

          <div className="flex items-start gap-2.5 p-3 bg-blue-50 rounded-xl border border-blue-200 text-xs text-blue-800">
            <CheckCircle2 size={13} className="text-blue-500 mt-0.5 flex-shrink-0" />
            <span><strong>DEMO_MODE=true</strong> activates synthetic fallback for all sources simultaneously — enabling fully offline demos with no external API dependencies.</span>
          </div>
        </CardContent>
      </Card>
    </div>
  );
}

function TabWAF() {
  return (
    <div className="space-y-4">
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
        {[
          {
            pillar: "Reliability",
            icon: RefreshCw,
            color: "green" as ColorKey,
            points: [
              "Multi-zone App Service deployment",
              "Health probe on /health endpoint",
              "Retry + exponential backoff on all external calls",
              "In-process joblib fallback if ML endpoint fails",
              "Synthetic data fallback if all sources fail",
            ],
          },
          {
            pillar: "Security",
            icon: ShieldCheck,
            color: "red" as ColorKey,
            points: [
              "System-Assigned Managed Identity on App Service",
              "Azure Key Vault for all secrets",
              "Microsoft Entra ID RBAC (3 roles)",
              "HTTPS-only, TLS 1.2+, HSTS",
              "No secrets in source code or env vars",
            ],
          },
          {
            pillar: "Cost Optimisation",
            icon: BarChart2,
            color: "blue" as ColorKey,
            points: [
              "Azure ML managed endpoint (pay per call)",
              "Autoscale App Service rules",
              "CDN caches static Next.js assets",
              "Microsoft Fabric unified analytics (no separate DW)",
              "Dev/prod parity — same IaC, different sizes",
            ],
          },
          {
            pillar: "Performance Efficiency",
            icon: Activity,
            color: "purple" as ColorKey,
            points: [
              "In-process fallback: < 50 ms inference latency",
              "Async FastAPI routes — no blocking I/O",
              "Recharts client-side — no server rendering overhead",
              "CDN edge caching for frontend",
              "Azure ML endpoint: p95 < 200 ms target",
            ],
          },
          {
            pillar: "Operational Excellence",
            icon: Monitor,
            color: "teal" as ColorKey,
            points: [
              "GitHub Actions CI/CD — lint, build, deploy",
              "Application Insights + Log Analytics",
              "Azure ML model drift monitoring",
              "Automated blue/green rollback on regression",
              "IaC with Bicep — all infra version-controlled",
            ],
          },
          {
            pillar: "Sustainability",
            icon: Globe,
            color: "green" as ColorKey,
            points: [
              "Southeast Asia Azure region (lower carbon factor)",
              "Consumption-based ML endpoint (no idle compute)",
              "Serverless Static Web Apps for frontend",
              "Microsoft Fabric — shared compute pool",
            ],
          },
        ].map(({ pillar, icon: Icon, color, points }) => {
          const c = COLOR_MAP[color];
          return (
            <div key={pillar} className={cn("rounded-2xl border p-5", c.border, c.bg)}>
              <div className="flex items-center gap-2 mb-3">
                <div className={cn("p-1.5 rounded-lg", c.iconBg)}>
                  <Icon size={13} className={c.iconText} />
                </div>
                <p className={cn("text-sm font-bold", c.title)}>{pillar}</p>
              </div>
              <ul className="space-y-1.5">
                {points.map((p) => (
                  <li key={p} className="flex items-start gap-1.5 text-xs text-slate-600">
                    <span className="mt-1.5 h-1 w-1 rounded-full bg-slate-400 flex-shrink-0" />
                    {p}
                  </li>
                ))}
              </ul>
            </div>
          );
        })}
      </div>
    </div>
  );
}

// ─── Tabs config ──────────────────────────────────────────────────────────────

const TABS = [
  { id: "flow",      label: "Data Flow",        component: TabFlow          },
  { id: "security",  label: "Security",          component: TabSecurity      },
  { id: "monitor",   label: "Monitoring",        component: TabMonitoring    },
  { id: "ml",        label: "Model Lifecycle",   component: TabModelLifecycle},
  { id: "quality",   label: "Data Quality",      component: TabDataQuality   },
  { id: "waf",       label: "Well-Architected",  component: TabWAF           },
] as const;

type TabId = (typeof TABS)[number]["id"];

// ─── Legend ───────────────────────────────────────────────────────────────────

const LEGEND = [
  { color: "#f97316", label: "Public Data / Ingestion" },
  { color: "#22c55e", label: "Storage / Lakehouse" },
  { color: "#3b82f6", label: "Azure ML" },
  { color: "#8b5cf6", label: "Backend / OpenAI" },
  { color: "#14b8a6", label: "Frontend" },
  { color: "#64748b", label: "Security / Identity" },
];

// ─── Page ─────────────────────────────────────────────────────────────────────

export default function ArchitecturePage() {
  const [tab, setTab] = useState<TabId>("flow");
  const ActiveTab = TABS.find((t) => t.id === tab)!.component;

  return (
    <div className="max-w-7xl mx-auto px-4 sm:px-6 py-8 space-y-6">
      {/* Header */}
      <div>
        <p className="section-label mb-1">Solution Architecture</p>
        <h1 className="text-2xl font-bold text-slate-900">SMP Forecast IQ on Azure</h1>
        <p className="text-slate-500 text-sm mt-1">
          Fabric → ADLS Gen2 → Azure ML → FastAPI → Next.js → Azure OpenAI · Malaysia NEM
        </p>
      </div>

      {/* Legend */}
      <div className="flex flex-wrap gap-3">
        {LEGEND.map(({ color, label }) => (
          <div key={label} className="flex items-center gap-1.5 text-xs text-slate-600">
            <span className="h-2.5 w-2.5 rounded-sm flex-shrink-0" style={{ backgroundColor: color }} />
            {label}
          </div>
        ))}
      </div>

      {/* Tab bar */}
      <div className="flex flex-wrap gap-1.5">
        {TABS.map((t) => (
          <button
            key={t.id}
            onClick={() => setTab(t.id)}
            className={cn("tab-button", tab === t.id && "active")}
          >
            {t.label}
          </button>
        ))}
      </div>

      {/* Active tab content */}
      <ActiveTab />
    </div>
  );
}
