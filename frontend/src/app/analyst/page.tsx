"use client";

// ─────────────────────────────────────────────────────────────────────────────
// /analyst  —  AI Market Analyst
// ─────────────────────────────────────────────────────────────────────────────

import { useEffect, useRef, useState } from "react";
import { Brain, Send, User, Zap, TrendingUp, AlertTriangle, Target } from "lucide-react";
import { Card, CardHeader, CardTitle, CardSubtitle, CardContent } from "@/components/ui/Card";
import { Skeleton } from "@/components/ui/Skeleton";
import { ConfidenceBadge } from "@/components/ui/Badge";
import { aiExplain, fetchWithMockFallback } from "@/lib/api";
import { MOCK_AI_EXPLAIN } from "@/lib/mock";
import { cn } from "@/lib/utils";
import type { ExplainType, AiExplainResponse } from "@/types";

// ─── Message types ────────────────────────────────────────────────────────────

interface Message {
  id: string;
  role: "user" | "assistant";
  text: string;
  confidence?: "HIGH" | "MEDIUM" | "LOW";
  explainType?: ExplainType;
  timestamp: Date;
  loading?: boolean;
}

// ─── Suggested prompts ────────────────────────────────────────────────────────

const PROMPTS: Array<{
  icon: React.ElementType;
  label: string;
  question: string;
  explainType: ExplainType;
  color: string;
}> = [
  {
    icon: TrendingUp, color: "blue",
    label: "Why is SMP rising?",
    question: "Why is SMP currently trending higher than the 184 RM/MWh baseline?",
    explainType: "forecast_drivers",
  },
  {
    icon: Target, color: "green",
    label: "What should I do?",
    question: "Based on the current forecast and procurement signal, what action should I take this week?",
    explainType: "next_action",
  },
  {
    icon: AlertTriangle, color: "amber",
    label: "What are the risks?",
    question: "What are the key risks and uncertainties in the current SMP forecast?",
    explainType: "risk_uncertainty",
  },
  {
    icon: Zap, color: "purple",
    label: "Executive summary",
    question: "Give me a concise executive summary of the current Malaysia NEM electricity market outlook.",
    explainType: "executive_summary",
  },
];

function PromptButton({ icon: Icon, label, color, onClick }: {
  icon: React.ElementType; label: string; color: string; onClick: () => void;
}) {
  const colors: Record<string, string> = {
    blue: "border-blue-200 bg-blue-50 text-blue-700 hover:bg-blue-100",
    green: "border-emerald-200 bg-emerald-50 text-emerald-700 hover:bg-emerald-100",
    amber: "border-amber-200 bg-amber-50 text-amber-700 hover:bg-amber-100",
    purple: "border-purple-200 bg-purple-50 text-purple-700 hover:bg-purple-100",
  };
  return (
    <button
      onClick={onClick}
      className={cn(
        "flex items-center gap-2 px-3 py-2 rounded-xl border text-sm font-medium transition-colors text-left",
        colors[color]
      )}
    >
      <Icon size={14} />
      {label}
    </button>
  );
}

// ─── Message bubble ────────────────────────────────────────────────────────────

function MessageBubble({ msg }: { msg: Message }) {
  const isUser = msg.role === "user";
  return (
    <div className={cn("flex gap-3 mb-4", isUser && "flex-row-reverse")}>
      {/* Avatar */}
      <div className={cn(
        "h-8 w-8 rounded-full flex items-center justify-center flex-shrink-0",
        isUser ? "bg-slate-200" : "bg-blue-100"
      )}>
        {isUser ? <User size={14} className="text-slate-600" /> : <Brain size={14} className="text-blue-600" />}
      </div>

      {/* Bubble */}
      <div className={cn("max-w-[80%]", isUser ? "items-end" : "items-start")}>
        <div className={cn(
          "px-4 py-3 rounded-2xl text-sm leading-relaxed",
          isUser
            ? "bg-blue-600 text-white rounded-tr-sm"
            : "bg-white border border-slate-200 text-slate-700 rounded-tl-sm shadow-sm"
        )}>
          {msg.loading ? (
            <div className="flex items-center gap-2">
              <div className="flex gap-1">
                <span className="h-1.5 w-1.5 rounded-full bg-blue-400 animate-bounce" style={{ animationDelay: "0ms" }} />
                <span className="h-1.5 w-1.5 rounded-full bg-blue-400 animate-bounce" style={{ animationDelay: "150ms" }} />
                <span className="h-1.5 w-1.5 rounded-full bg-blue-400 animate-bounce" style={{ animationDelay: "300ms" }} />
              </div>
              <span className="text-slate-400 text-xs">GPT-4o is thinking…</span>
            </div>
          ) : (
            <p className="whitespace-pre-wrap">{msg.text}</p>
          )}
        </div>
        {/* Metadata */}
        {!isUser && !msg.loading && (
          <div className="flex items-center gap-2 mt-1.5 ml-1">
            {msg.confidence && <ConfidenceBadge confidence={msg.confidence} />}
            <span className="text-xs text-slate-400">{msg.timestamp.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}</span>
            <span className="text-xs text-slate-300">· Azure OpenAI GPT-4o</span>
          </div>
        )}
      </div>
    </div>
  );
}

// ─── Main ─────────────────────────────────────────────────────────────────────

export default function AnalystPage() {
  const [messages, setMessages] = useState<Message[]>([
    {
      id: "welcome",
      role: "assistant",
      text: "Hello! I'm your AI Market Analyst, powered by GPT-4o on Azure. I can explain SMP forecasts, identify key price drivers, assess risks, and recommend procurement actions.\n\nAll my responses are grounded in model data — I won't invent numbers or market events. Try one of the suggested prompts below, or ask me anything.",
      confidence: "HIGH",
      timestamp: new Date(),
    },
  ]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const bottomRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages]);

  const ask = async (question: string, explainType: ExplainType = "executive_summary") => {
    if (busy || !question.trim()) return;
    setBusy(true);

    const userMsg: Message = {
      id: crypto.randomUUID(),
      role: "user",
      text: question.trim(),
      timestamp: new Date(),
    };

    const loadingMsg: Message = {
      id: crypto.randomUUID(),
      role: "assistant",
      text: "",
      loading: true,
      timestamp: new Date(),
    };

    setMessages((prev) => [...prev, userMsg, loadingMsg]);
    setInput("");

    try {
      const resp = await fetchWithMockFallback(
        () => aiExplain({ explain_type: explainType, extra_question: question }),
        MOCK_AI_EXPLAIN[explainType] ?? MOCK_AI_EXPLAIN["executive_summary"]
      );

      const aiMsg: Message = {
        id: loadingMsg.id,
        role: "assistant",
        text: resp.explanation,
        confidence: resp.confidence,
        explainType,
        timestamp: new Date(),
      };

      setMessages((prev) => prev.map((m) => m.id === loadingMsg.id ? aiMsg : m));
    } finally {
      setBusy(false);
    }
  };

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    ask(input, "executive_summary");
  };

  return (
    <div className="max-w-4xl mx-auto px-4 sm:px-6 py-8 space-y-6">
      {/* Header */}
      <div>
        <p className="section-label mb-1">AI Market Analyst</p>
        <h1 className="text-2xl font-bold text-slate-900">Ask About the Malaysia NEM Market</h1>
        <p className="text-slate-500 text-sm mt-1">GPT-4o on Azure · grounded in model forecast data · no hallucinations</p>
      </div>

      {/* Suggested prompts */}
      <div>
        <p className="section-label mb-3">Suggested Prompts</p>
        <div className="flex flex-wrap gap-2">
          {PROMPTS.map((p) => (
            <PromptButton key={p.explainType} icon={p.icon} label={p.label} color={p.color}
              onClick={() => ask(p.question, p.explainType)} />
          ))}
        </div>
      </div>

      {/* Chat area */}
      <Card className="flex flex-col" style={{ height: "520px" }}>
        <CardHeader className="flex-shrink-0 border-b border-slate-100">
          <div className="flex items-center gap-2">
            <div className="p-1.5 rounded-lg bg-blue-100"><Brain size={14} className="text-blue-600" /></div>
            <CardTitle>Chat</CardTitle>
            <div className="ml-auto flex items-center gap-1.5 text-xs text-emerald-600">
              <div className="h-1.5 w-1.5 rounded-full bg-emerald-500 animate-pulse" />
              Azure OpenAI
            </div>
          </div>
        </CardHeader>

        {/* Messages */}
        <div className="flex-1 overflow-y-auto px-4 py-4">
          {messages.map((msg) => <MessageBubble key={msg.id} msg={msg} />)}
          <div ref={bottomRef} />
        </div>

        {/* Input */}
        <div className="flex-shrink-0 border-t border-slate-100 p-4">
          <form onSubmit={handleSubmit} className="flex gap-2">
            <input
              value={input}
              onChange={(e) => setInput(e.target.value)}
              disabled={busy}
              placeholder="Ask anything about SMP, fuel mix, procurement strategy…"
              className="flex-1 px-4 py-2.5 rounded-xl border border-slate-200 bg-white text-sm text-slate-800 placeholder:text-slate-400 focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-transparent disabled:opacity-50"
            />
            <button
              type="submit"
              disabled={busy || !input.trim()}
              className="px-4 py-2.5 rounded-xl bg-blue-600 text-white hover:bg-blue-500 disabled:opacity-40 transition-colors flex items-center gap-1.5 text-sm font-medium"
            >
              <Send size={14} />
              Send
            </button>
          </form>
          <p className="text-xs text-slate-400 mt-2 text-center">
            All responses grounded in model data · Azure OpenAI GPT-4o · Malaysia NEM context only
          </p>
        </div>
      </Card>
    </div>
  );
}
