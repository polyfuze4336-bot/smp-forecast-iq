"use client";

// ─────────────────────────────────────────────────────────────────────────────
// /storyline  —  Client Demo Storyline
// Mirrors docs/demo-storyline.md — single source of truth: src/lib/storyline.ts
// ─────────────────────────────────────────────────────────────────────────────

import { useState } from "react";
import Link from "next/link";
import {
  ChevronLeft, ChevronRight, CheckCircle2, Play,
  Terminal, Quote, Lightbulb, Rocket, ArrowRight
} from "lucide-react";
import { Card, CardHeader, CardTitle, CardSubtitle, CardContent } from "@/components/ui/Card";
import {
  OPENING, OPENING_BODY, BUSINESS_PROBLEM, PROBLEM_DRIVERS,
  DEMO_STEPS, WOW_MOMENTS, PRODUCTION_ROADMAP,
} from "@/lib/storyline";
import { cn } from "@/lib/utils";
import type { DemoStep } from "@/types";

// ─── Step progress dot ────────────────────────────────────────────────────────

function StepDot({ index, current }: { index: number; current: number }) {
  const isActive = index === current;
  const isDone = index < current;
  return (
    <div className={cn(
      "h-8 w-8 rounded-full flex items-center justify-center text-xs font-bold flex-shrink-0 transition-all",
      isActive  ? "bg-blue-600 text-white ring-4 ring-blue-100 scale-110"
      : isDone  ? "bg-emerald-500 text-white"
                : "bg-slate-100 text-slate-400"
    )}>
      {isDone ? <CheckCircle2 size={14} /> : index + 1}
    </div>
  );
}

// ─── Step card ────────────────────────────────────────────────────────────────

function StepCard({ step, index }: { step: DemoStep; index: number }) {
  return (
    <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
      {/* Main content */}
      <Card className="lg:col-span-2">
        <CardContent className="py-6">
          <div className="flex items-start gap-4">
            <div className="h-12 w-12 rounded-2xl bg-blue-600 text-white flex items-center justify-center text-xl font-bold flex-shrink-0">
              {index + 1}
            </div>
            <div className="flex-1 min-w-0">
              <h2 className="text-xl font-bold text-slate-900 mb-1.5">{step.title}</h2>
              <p className="text-slate-600 leading-relaxed">{step.description}</p>

              {/* Highlight pill */}
              {step.highlight && (
                <div className="mt-4 flex items-start gap-2.5 p-3.5 bg-blue-50 rounded-xl border border-blue-100">
                  <Lightbulb size={14} className="text-blue-500 mt-0.5 flex-shrink-0" />
                  <p className="text-sm text-blue-800 font-medium leading-relaxed">{step.highlight}</p>
                </div>
              )}

              {/* UI action */}
              {step.ui_action && (
                <div className="mt-4">
                  <p className="text-xs font-semibold text-slate-400 uppercase tracking-wider mb-1.5">
                    What to Show
                  </p>
                  <p className="text-sm text-slate-600 leading-relaxed">{step.ui_action}</p>
                </div>
              )}

              {/* API call */}
              {step.api_call && step.api_call !== "— (architecture is static)" && (
                <div className="mt-4">
                  <div className="flex items-center gap-1.5 mb-1.5">
                    <Terminal size={11} className="text-slate-400" />
                    <p className="text-xs text-slate-400 font-mono uppercase tracking-wider">API endpoint</p>
                  </div>
                  <div className="bg-slate-900 rounded-xl px-4 py-3">
                    <code className="text-xs text-emerald-400 font-mono break-all">{step.api_call}</code>
                  </div>
                </div>
              )}
            </div>
          </div>
        </CardContent>
      </Card>

      {/* Speaker notes */}
      <Card className="bg-amber-50 border-amber-200">
        <CardHeader>
          <CardTitle className="text-amber-900">Speaker Notes</CardTitle>
          <CardSubtitle className="text-amber-700">For presenter only · ~{step.duration_minutes} min</CardSubtitle>
        </CardHeader>
        <CardContent>
          <p className="text-sm text-amber-800 leading-relaxed">
            {step.ui_action ?? "Walk through this step naturally."}
          </p>
          {step.highlight && (
            <div className="mt-4 pt-4 border-t border-amber-200">
              <p className="text-xs font-semibold text-amber-700 mb-1">Key talking point:</p>
              <p className="text-xs text-amber-700 leading-relaxed italic">"{step.highlight}"</p>
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}

// ─── Main page ────────────────────────────────────────────────────────────────

export default function StorylinePage() {
  const [current, setCurrent] = useState(0);
  const [showFullPage, setShowFullPage] = useState(false);
  const total = DEMO_STEPS.length;
  const step = DEMO_STEPS[current];

  return (
    <div className="max-w-5xl mx-auto px-4 sm:px-6 py-8 space-y-10">

      {/* ── Header ── */}
      <div className="flex items-start justify-between gap-4 flex-wrap">
        <div>
          <p className="section-label mb-1">Client Demo Storyline</p>
          <h1 className="text-2xl font-bold text-slate-900">15-Minute Executive Demo</h1>
          <p className="text-slate-500 text-sm mt-1">
            7-step walkthrough · Finance Director / CFO / Procurement Manager
          </p>
        </div>
        <button
          onClick={() => setShowFullPage((v) => !v)}
          className="inline-flex items-center gap-2 px-4 py-2 rounded-xl bg-white border border-slate-200 text-slate-600 text-sm font-medium hover:bg-slate-50 transition-colors"
        >
          {showFullPage ? "Show Interactive View" : "Show Full Briefing"}
          <ArrowRight size={14} />
        </button>
      </div>

      {/* ══════════════════════════════════════════════════════════════
          INTERACTIVE STEP VIEW
      ══════════════════════════════════════════════════════════════ */}
      {!showFullPage && (
        <>
          {/* Progress bar */}
          <div>
            <div className="flex items-center gap-0">
              {DEMO_STEPS.map((_, i) => (
                <div key={i} className="flex items-center flex-1">
                  <button onClick={() => setCurrent(i)}>
                    <StepDot index={i} current={current} />
                  </button>
                  {i < DEMO_STEPS.length - 1 && (
                    <div className={cn("h-0.5 flex-1 mx-1 rounded transition-colors",
                      i < current ? "bg-emerald-400" : "bg-slate-200")} />
                  )}
                </div>
              ))}
            </div>
            <div className="flex justify-between text-xs text-slate-400 mt-1">
              <span>Start</span>
              <span>Step {current + 1} of {total} · ~{DEMO_STEPS[current].duration_minutes} min</span>
              <span>End</span>
            </div>
          </div>

          {/* Step card */}
          <StepCard step={step} index={current} />

          {/* Navigation */}
          <div className="flex items-center justify-between">
            <button
              onClick={() => setCurrent((c) => Math.max(0, c - 1))}
              disabled={current === 0}
              className="inline-flex items-center gap-2 px-5 py-2.5 rounded-xl bg-white border border-slate-200 text-slate-600 font-medium text-sm hover:bg-slate-50 disabled:opacity-40 transition-colors"
            >
              <ChevronLeft size={16} /> Previous
            </button>

            <div className="flex items-center gap-2">
              {DEMO_STEPS.map((_, i) => (
                <button key={i} onClick={() => setCurrent(i)}
                  className={cn("h-2 rounded-full transition-all",
                    i === current ? "w-6 bg-blue-600" : "w-2 bg-slate-300 hover:bg-slate-400")} />
              ))}
            </div>

            {current < total - 1 ? (
              <button
                onClick={() => setCurrent((c) => Math.min(total - 1, c + 1))}
                className="inline-flex items-center gap-2 px-5 py-2.5 rounded-xl bg-blue-600 text-white font-medium text-sm hover:bg-blue-500 transition-colors"
              >
                Next <ChevronRight size={16} />
              </button>
            ) : (
              <button onClick={() => setCurrent(0)}
                className="inline-flex items-center gap-2 px-5 py-2.5 rounded-xl bg-emerald-600 text-white font-medium text-sm hover:bg-emerald-500 transition-colors"
              >
                <Play size={14} /> Restart
              </button>
            )}
          </div>

          {/* Step overview list */}
          <Card>
            <CardHeader>
              <CardTitle>All Steps</CardTitle>
              <CardSubtitle>Click any step to jump to it</CardSubtitle>
            </CardHeader>
            <CardContent>
              <div className="space-y-1">
                {DEMO_STEPS.map((s, i) => (
                  <button key={s.id} onClick={() => setCurrent(i)}
                    className={cn(
                      "w-full flex items-center gap-3 px-4 py-2.5 rounded-xl text-left transition-colors text-sm",
                      i === current  ? "bg-blue-50 text-blue-700 font-medium"
                      : i < current ? "text-emerald-700 hover:bg-emerald-50"
                                    : "text-slate-600 hover:bg-slate-50"
                    )}
                  >
                    <span className={cn(
                      "h-5 w-5 rounded-full flex items-center justify-center text-xs font-bold flex-shrink-0",
                      i === current  ? "bg-blue-600 text-white"
                      : i < current ? "bg-emerald-500 text-white"
                                    : "bg-slate-200 text-slate-500"
                    )}>
                      {i < current ? "✓" : i + 1}
                    </span>
                    <span className="flex-1">{s.title}</span>
                    <span className="text-xs text-slate-300">{s.duration_minutes} min</span>
                  </button>
                ))}
              </div>
            </CardContent>
          </Card>
        </>
      )}

      {/* ══════════════════════════════════════════════════════════════
          FULL BRIEFING VIEW
      ══════════════════════════════════════════════════════════════ */}
      {showFullPage && (
        <div className="space-y-12">

          {/* 1. Opening */}
          <section>
            <p className="section-label mb-4">1 · Opening</p>
            <blockquote className="border-l-4 border-blue-500 pl-5 py-2 mb-5">
              <Quote size={18} className="text-blue-300 mb-2" />
              <p className="text-xl font-semibold text-slate-800 leading-snug italic">"{OPENING}"</p>
            </blockquote>
            <p className="text-slate-600 leading-relaxed whitespace-pre-line">{OPENING_BODY}</p>
          </section>

          {/* 2. Business Problem */}
          <section>
            <p className="section-label mb-4">2 · Business Problem</p>
            <blockquote className="border-l-4 border-amber-400 pl-5 py-2 mb-6">
              <p className="text-lg font-semibold text-slate-800 italic">"{BUSINESS_PROBLEM}"</p>
            </blockquote>
            <div className="overflow-x-auto">
              <table className="w-full text-sm border-collapse">
                <thead>
                  <tr className="border-b-2 border-slate-200">
                    <th className="text-left py-2.5 px-3 text-slate-500 font-semibold">Driver</th>
                    <th className="text-left py-2.5 px-3 text-slate-500 font-semibold">Impact on SMP</th>
                    <th className="text-left py-2.5 px-3 text-slate-500 font-semibold">Source</th>
                  </tr>
                </thead>
                <tbody>
                  {PROBLEM_DRIVERS.map((d, i) => (
                    <tr key={d.driver} className={cn("border-b border-slate-100", i % 2 === 0 ? "bg-white" : "bg-slate-50/50")}>
                      <td className="py-2.5 px-3 font-medium text-slate-800">{d.driver}</td>
                      <td className="py-2.5 px-3 text-slate-600">{d.impact}</td>
                      <td className="py-2.5 px-3 text-slate-400 text-xs font-mono">{d.source}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>

          {/* 3. Demo Steps */}
          <section>
            <p className="section-label mb-6">3 · Demo Flow</p>
            <div className="space-y-8">
              {DEMO_STEPS.map((s, i) => (
                <StepCard key={s.id} step={s} index={i} />
              ))}
            </div>
          </section>

          {/* 4. Wow Moments */}
          <section>
            <p className="section-label mb-4">4 · Wow Moments</p>
            <p className="text-sm text-slate-500 mb-6">
              These are the moments that tend to generate the most engagement from executive audiences.
            </p>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              {WOW_MOMENTS.map((w, i) => (
                <div key={i} className="flex items-start gap-4 p-4 bg-white border border-slate-200 rounded-2xl shadow-sm">
                  <span className="text-2xl flex-shrink-0">{w.icon}</span>
                  <div>
                    <p className="font-semibold text-slate-900 text-sm mb-1">{w.title}</p>
                    <p className="text-xs text-slate-500 leading-relaxed">{w.detail}</p>
                  </div>
                </div>
              ))}
            </div>
          </section>

          {/* 5. Production Roadmap */}
          <section>
            <p className="section-label mb-4">5 · Production Roadmap</p>
            <p className="text-sm text-slate-500 mb-6">
              The demo shows a working proof of concept. Here is what a production deployment would add.
            </p>
            <div className="space-y-3">
              {PRODUCTION_ROADMAP.map((item) => {
                const effortColor =
                  item.effort === "Low"    ? "bg-emerald-50 text-emerald-700 border-emerald-200"
                  : item.effort === "High" ? "bg-red-50 text-red-600 border-red-200"
                                           : "bg-amber-50 text-amber-700 border-amber-200";
                return (
                  <div key={item.priority} className="flex items-start gap-4 p-4 bg-white border border-slate-200 rounded-2xl shadow-sm">
                    <div className="h-7 w-7 rounded-full bg-slate-100 text-slate-600 flex items-center justify-center text-xs font-bold flex-shrink-0">
                      {item.priority}
                    </div>
                    <div className="flex-1 min-w-0">
                      <div className="flex items-center justify-between gap-2 flex-wrap mb-0.5">
                        <p className="font-semibold text-slate-900 text-sm">{item.title}</p>
                        <span className={cn("text-xs font-medium px-2 py-0.5 rounded-full border", effortColor)}>
                          {item.effort}
                        </span>
                      </div>
                      <p className="text-xs text-slate-500 leading-relaxed">{item.detail}</p>
                    </div>
                  </div>
                );
              })}
            </div>
            <div className="mt-6 p-4 bg-slate-900 rounded-2xl text-white">
              <div className="flex items-center gap-2 mb-3">
                <Rocket size={16} className="text-blue-400" />
                <p className="font-semibold text-sm">Estimated Timeline to Production</p>
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-4 gap-3">
                {[
                  { phase: "Data Engineering",   duration: "3–4 weeks" },
                  { phase: "MLOps Hardening",    duration: "2–3 weeks" },
                  { phase: "RBAC + Security",    duration: "1–2 weeks" },
                  { phase: "Power BI Connector", duration: "1 week"    },
                ].map((row) => (
                  <div key={row.phase} className="bg-white/5 rounded-xl px-3 py-2.5">
                    <p className="text-xs text-slate-400">{row.phase}</p>
                    <p className="text-sm font-semibold text-white mt-0.5">{row.duration}</p>
                  </div>
                ))}
              </div>
              <p className="text-xs text-slate-400 mt-3">Total: 7–10 weeks to production-grade deployment</p>
            </div>
          </section>

          {/* Pre-demo checklist */}
          <section>
            <Card className="bg-slate-50 border-slate-200">
              <CardHeader>
                <CardTitle>Pre-Demo Checklist</CardTitle>
              </CardHeader>
              <CardContent>
                <ul className="space-y-2 text-sm text-slate-600">
                  {[
                    "Backend running: cd backend && uvicorn main:app --reload --port 8000",
                    "Frontend running: cd frontend && npm run dev",
                    "DEMO_MODE=true in backend/.env",
                    "Browser tabs pre-opened: localhost:3000, localhost:3000/forecast, localhost:8000/docs",
                    "Screen saver and notifications off",
                    "SMP baseline talking point: RM 184/MWh",
                  ].map((item, i) => (
                    <li key={i} className="flex items-start gap-2.5">
                      <span className="mt-0.5 h-4 w-4 rounded border border-slate-300 flex-shrink-0" />
                      <code className="text-xs leading-relaxed font-mono text-slate-700">{item}</code>
                    </li>
                  ))}
                </ul>
              </CardContent>
            </Card>
          </section>

          {/* CTA */}
          <div className="text-center py-6">
            <button
              onClick={() => { setShowFullPage(false); setCurrent(0); }}
              className="inline-flex items-center gap-2 px-6 py-3 rounded-xl bg-blue-600 text-white font-semibold hover:bg-blue-500 transition-colors"
            >
              <Play size={16} /> Run Interactive Demo
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
