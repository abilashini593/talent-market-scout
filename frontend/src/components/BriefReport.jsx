import React, { useState } from "react";
import {
  CheckCircle2,
  Copy,
  Download,
  FileJson,
  FileText,
  ShieldAlert,
  TrendingUp,
} from "lucide-react";
import MarketCharts from "./MarketCharts.jsx";

const CONFIDENCE_STYLES = {
  High: "bg-emerald-100 text-emerald-800 border-emerald-200",
  Medium: "bg-amber-100 text-amber-800 border-amber-200",
  Low: "bg-slate-100 text-slate-700 border-slate-200",
};

const OUTLOOK_STYLES = {
  Favourable: "bg-emerald-50 border-emerald-300 text-emerald-900",
  Competitive: "bg-amber-50 border-amber-300 text-amber-900",
  "Hard to fill": "bg-rose-50 border-rose-300 text-rose-900",
};

export default function BriefReport({ brief, markdown, stats }) {
  const [copied, setCopied] = useState(false);

  if (!brief) return null;

  const downloadFile = (content, filename, mimeType) => {
    const blob = new Blob([content], { type: mimeType });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    a.click();
    URL.revokeObjectURL(url);
  };

  const handleCopyMd = async () => {
    if (!markdown) return;
    await navigator.clipboard.writeText(markdown);
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  };

  const notes = brief.run_notes;
  const sal = stats?.salary || {};
  const medianStr =
    sal.median != null ? `${sal.currency} ${Number(sal.median).toLocaleString()}` : "Undisclosed";

  return (
    <div className="space-y-6">
      {/* Top Outlook & Export Header */}
      <div className={`rounded-2xl border p-6 shadow-sm ${OUTLOOK_STYLES[brief.hiring_outlook] || "bg-white border-slate-200"}`}>
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="space-y-1.5 max-w-3xl">
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-xs font-bold uppercase tracking-wider px-2.5 py-1 rounded-full bg-white/80 border border-current/20">
                Hiring Outlook: {brief.hiring_outlook}
              </span>
              <span className="text-xs text-slate-600">
                {brief.role} · {brief.location}
              </span>
            </div>
            <p className="text-sm font-medium">{brief.hiring_outlook_reason}</p>
          </div>

          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              onClick={() =>
                downloadFile(
                  JSON.stringify(brief, null, 2),
                  `${brief.role.toLowerCase().replace(/\s+/g, "_")}_brief.json`,
                  "application/json"
                )
              }
              className="inline-flex items-center gap-1.5 text-xs font-medium px-3 py-2 rounded-lg bg-white border border-slate-300 hover:bg-slate-50 text-slate-700"
            >
              <FileJson className="w-3.5 h-3.5" />
              JSON
            </button>
            <button
              type="button"
              onClick={() =>
                downloadFile(
                  markdown || "",
                  `${brief.role.toLowerCase().replace(/\s+/g, "_")}_brief.md`,
                  "text/markdown"
                )
              }
              className="inline-flex items-center gap-1.5 text-xs font-medium px-3 py-2 rounded-lg bg-white border border-slate-300 hover:bg-slate-50 text-slate-700"
            >
              <Download className="w-3.5 h-3.5" />
              Markdown
            </button>
            <button
              type="button"
              onClick={handleCopyMd}
              className="inline-flex items-center gap-1.5 text-xs font-medium px-3 py-2 rounded-lg bg-white border border-slate-300 hover:bg-slate-50 text-slate-700"
            >
              {copied ? <CheckCircle2 className="w-3.5 h-3.5 text-emerald-600" /> : <Copy className="w-3.5 h-3.5" />}
              {copied ? "Copied" : "Copy MD"}
            </button>
          </div>
        </div>
      </div>

      {/* KPI Strip */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
        <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-sm">
          <p className="text-xs font-medium text-slate-500">Relevant Postings</p>
          <p className="text-2xl font-bold text-slate-900 mt-1">{notes.postings_analysed_relevant}</p>
          <p className="text-xs text-slate-400 mt-0.5">
            from {notes.postings_fetched_raw} raw / {notes.postings_after_dedupe} deduped
          </p>
        </div>
        <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-sm">
          <p className="text-xs font-medium text-slate-500">Median Verified Pay</p>
          <p className="text-2xl font-bold text-slate-900 mt-1">{medianStr}</p>
          <p className="text-xs text-slate-400 mt-0.5">
            {notes.employer_disclosed_salary_count}/{notes.postings_analysed_relevant} employer-disclosed
          </p>
        </div>
        <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-sm">
          <p className="text-xs font-medium text-slate-500">Unique Employers</p>
          <p className="text-2xl font-bold text-slate-900 mt-1">{stats?.unique_employers ?? 0}</p>
          <p className="text-xs text-slate-400 mt-0.5">{stats?.postings_7d ?? 0} posted in last 7 days</p>
        </div>
        <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-sm">
          <p className="text-xs font-medium text-slate-500">Search Retries / API Calls</p>
          <p className="text-2xl font-bold text-slate-900 mt-1">
            {notes.search_retries_used}/2 · {notes.total_api_calls}/10
          </p>
          <p className="text-xs text-slate-400 mt-0.5">
            {notes.predicted_salary_count} predicted salaries excluded
          </p>
        </div>
      </div>

      {/* Summary & Recommendations */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        <div className="lg:col-span-2 bg-white rounded-2xl border border-slate-200 p-6 shadow-sm space-y-3">
          <div className="flex items-center gap-2 text-slate-900 font-semibold">
            <FileText className="w-4 h-4 text-brand-600" />
            Executive Summary
          </div>
          <p className="text-sm text-slate-700 leading-relaxed">{brief.summary}</p>
        </div>

        <div className="bg-white rounded-2xl border border-slate-200 p-6 shadow-sm space-y-3">
          <div className="flex items-center gap-2 text-slate-900 font-semibold">
            <TrendingUp className="w-4 h-4 text-brand-600" />
            CSM Recommendations
          </div>
          <div className="text-xs space-y-2 text-slate-700">
            <div>
              <span className="font-semibold text-slate-900">Suggested Title:</span>{" "}
              {brief.recommendations.suggested_job_title}
            </div>
            <div>
              <span className="font-semibold text-slate-900">Salary Band:</span>{" "}
              {brief.recommendations.salary_band}
            </div>
            <div>
              <span className="font-semibold text-slate-900 block mb-1">Lead JD Skills:</span>
              <div className="flex flex-wrap gap-1.5">
                {(brief.recommendations.top_skills_to_lead || []).map((skill) => (
                  <span
                    key={skill}
                    className="px-2 py-0.5 rounded-md bg-brand-50 text-brand-700 font-medium"
                  >
                    {skill}
                  </span>
                ))}
              </div>
            </div>
            <p className="text-slate-600 pt-1">{brief.recommendations.sourcing_strategy_note}</p>
          </div>
        </div>
      </div>

      {/* Evidence-Backed Insights */}
      <div className="bg-white rounded-2xl border border-slate-200 p-6 shadow-sm space-y-4">
        <h3 className="text-base font-semibold text-slate-900">Evidence-Backed Insights</h3>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          {brief.insights.map((ins) => (
            <div key={ins.title} className="rounded-xl border border-slate-200 p-4 bg-slate-50/50 space-y-2">
              <div className="flex items-center justify-between gap-2">
                <h4 className="text-sm font-semibold text-slate-900">{ins.title}</h4>
                <span
                  className={`text-[11px] font-semibold px-2.5 py-0.5 rounded-full border ${
                    CONFIDENCE_STYLES[ins.confidence] || CONFIDENCE_STYLES.Low
                  }`}
                >
                  {ins.confidence} Confidence
                </span>
              </div>
              <p className="text-xs font-mono text-slate-500">
                n={ins.sample_size}/{ins.denominator} {ins.population_label}
              </p>
              <p className="text-sm text-slate-700 leading-relaxed">{ins.finding}</p>
            </div>
          ))}
        </div>
      </div>

      {/* Charts */}
      <MarketCharts stats={stats} />

      {/* Run Notes & Audit Trail */}
      <div className="bg-white rounded-2xl border border-slate-200 p-6 shadow-sm space-y-4">
        <div className="flex items-center gap-2 text-slate-900 font-semibold">
          <ShieldAlert className="w-4 h-4 text-slate-500" />
          Run Notes & Audit Trail
        </div>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-6 text-xs text-slate-700">
          <div className="space-y-2">
            <h4 className="font-semibold text-slate-900 uppercase tracking-wider">Clarifications (Step 2)</h4>
            {notes.questions_asked.length > 0 ? (
              <ul className="space-y-1.5 list-disc pl-4">
                {notes.questions_asked.map((q) => (
                  <li key={q}>
                    <span className="font-medium">{q}</span> →{" "}
                    <span className="text-brand-700">{notes.answers_given?.[q] || "No answer (defaulted)"}</span>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="text-slate-500">Request was unambiguous; Step 2 pause was skipped.</p>
            )}
          </div>

          <div className="space-y-2">
            <h4 className="font-semibold text-slate-900 uppercase tracking-wider">Data & Assumptions</h4>
            <ul className="space-y-1 list-disc pl-4">
              <li>
                Salary records: {notes.employer_disclosed_salary_count} verified disclosed,{" "}
                {notes.predicted_salary_count} predicted (excluded),{" "}
                {notes.excluded_unverifiable_period_count} unverifiable period (excluded).
              </li>
              {(notes.assumptions || []).map((a, i) => (
                <li key={i}>{a}</li>
              ))}
              {(notes.fx_conversions || []).map((fx, i) => (
                <li key={`fx-${i}`}>
                  FX: {fx.from_currency} → {fx.to_currency} @ {fx.rate} ({fx.date}, {fx.source})
                </li>
              ))}
              {(notes.api_errors || []).map((err, i) => (
                <li key={`err-${i}`} className="text-rose-600">
                  API Notice: {err}
                </li>
              ))}
            </ul>
          </div>
        </div>
      </div>
    </div>
  );
}
