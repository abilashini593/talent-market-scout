import React, { useState } from "react";
import { HelpCircle, Send, Sliders } from "lucide-react";

export default function InterruptPanel({ interrupt, threadId, currency, onResume, isLoading }) {
  const isClarify = interrupt?.interrupt_type === "clarify";
  const questions = interrupt?.questions || [];
  const proposedPlan = interrupt?.proposed_plan || {};

  const [answers, setAnswers] = useState(() => {
    const initial = {};
    questions.forEach((q) => {
      initial[q] = "";
    });
    return initial;
  });

  const [titleVariantsText, setTitleVariantsText] = useState(
    (proposedPlan.title_variants || []).join(", ")
  );
  const [locationQuery, setLocationQuery] = useState(proposedPlan.location_query || "");
  const [maxDaysOld, setMaxDaysOld] = useState(proposedPlan.max_days_old || 30);

  const handleClarifySubmit = (e) => {
    e.preventDefault();
    const trimmedCurr = (currency || "").trim().toUpperCase();
    onResume(trimmedCurr ? { answers, currency: trimmedCurr } : { answers });
  };

  const handlePlanSubmit = (e) => {
    e.preventDefault();
    const variants = titleVariantsText
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean);
    const trimmedCurr = (currency || "").trim().toUpperCase();
    onResume({
      approved_plan: {
        title_variants: variants.length ? variants : proposedPlan.title_variants,
        location_query: locationQuery,
        max_days_old: Number(maxDaysOld) || 30,
      },
      ...(trimmedCurr ? { currency: trimmedCurr } : {}),
    });
  };

  return (
    <div className="bg-amber-50/70 border-2 border-amber-300 rounded-2xl p-6 shadow-sm space-y-4">
      <div className="flex items-start justify-between gap-4">
        <div className="flex items-start gap-3">
          <div className="p-2.5 rounded-xl bg-amber-100 text-amber-700">
            {isClarify ? <HelpCircle className="w-5 h-5" /> : <Sliders className="w-5 h-5" />}
          </div>
          <div>
            <span className="inline-block text-[11px] font-semibold uppercase tracking-wider text-amber-800 bg-amber-200/70 px-2 py-0.5 rounded-full">
              Human-in-the-Loop Pause · LangGraph interrupt()
            </span>
            <h3 className="text-lg font-semibold text-slate-900 mt-1">
              {isClarify ? "Clarification Needed Before Searching" : "Review & Approve Search Plan"}
            </h3>
            <p className="text-sm text-slate-600 mt-0.5">{interrupt?.reason}</p>
          </div>
        </div>
        <span className="text-xs font-mono text-slate-500 bg-white px-2.5 py-1 rounded-md border border-slate-200">
          thread: {threadId.slice(0, 8)}...
        </span>
      </div>

      {isClarify ? (
        <form onSubmit={handleClarifySubmit} className="space-y-4">
          {questions.map((q, idx) => (
            <div key={q} className="bg-white rounded-xl p-4 border border-amber-200">
              <label className="block text-sm font-medium text-slate-800 mb-2">
                {idx + 1}. {q}
              </label>
              <input
                type="text"
                value={answers[q] || ""}
                onChange={(e) => setAnswers({ ...answers, [q]: e.target.value })}
                placeholder="Type your answer (leave blank if unsure to proceed with broad defaults)"
                className="w-full px-3 py-2 text-sm border border-slate-300 rounded-lg focus:ring-2 focus:ring-amber-500 focus:border-amber-500 outline-none"
              />
            </div>
          ))}
          <div className="flex justify-end">
            <button
              type="submit"
              disabled={isLoading}
              className="inline-flex items-center gap-2 px-5 py-2.5 rounded-xl bg-amber-600 hover:bg-amber-700 disabled:opacity-60 text-white text-sm font-semibold shadow-sm transition"
            >
              <Send className="w-4 h-4" />
              {isLoading ? "Resuming Graph..." : "Resume Agent with Answers"}
            </button>
          </div>
        </form>
      ) : (
        <form onSubmit={handlePlanSubmit} className="space-y-4 bg-white rounded-xl p-4 border border-amber-200">
          <div>
            <label className="block text-xs font-medium text-slate-600 mb-1">
              Title Variants (comma-separated)
            </label>
            <input
              type="text"
              value={titleVariantsText}
              onChange={(e) => setTitleVariantsText(e.target.value)}
              className="w-full px-3 py-2 text-sm border border-slate-300 rounded-lg focus:ring-2 focus:ring-amber-500 outline-none"
            />
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <div>
              <label className="block text-xs font-medium text-slate-600 mb-1">
                Adzuna Location Query
              </label>
              <input
                type="text"
                value={locationQuery}
                onChange={(e) => setLocationQuery(e.target.value)}
                className="w-full px-3 py-2 text-sm border border-slate-300 rounded-lg focus:ring-2 focus:ring-amber-500 outline-none"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-600 mb-1">
                Recency Window (days)
              </label>
              <input
                type="number"
                min={7}
                max={90}
                value={maxDaysOld}
                onChange={(e) => setMaxDaysOld(e.target.value)}
                className="w-full px-3 py-2 text-sm border border-slate-300 rounded-lg focus:ring-2 focus:ring-amber-500 outline-none"
              />
            </div>
          </div>
          <div className="flex justify-end">
            <button
              type="submit"
              disabled={isLoading}
              className="inline-flex items-center gap-2 px-5 py-2.5 rounded-xl bg-amber-600 hover:bg-amber-700 disabled:opacity-60 text-white text-sm font-semibold shadow-sm transition"
            >
              <Send className="w-4 h-4" />
              {isLoading ? "Fetching Postings..." : "Approve Plan & Fetch Postings"}
            </button>
          </div>
        </form>
      )}
    </div>
  );
}
