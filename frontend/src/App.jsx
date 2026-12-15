import React, { useEffect, useState } from "react";
import { Activity, AlertCircle, BookOpen, CheckCircle2, Clock } from "lucide-react";
import { checkBackendHealth, fetchSamples, resumeScoutRun, startScoutRun } from "./api/client.js";
import BriefReport from "./components/BriefReport.jsx";
import InterruptPanel from "./components/InterruptPanel.jsx";
import RequestForm from "./components/RequestForm.jsx";

export default function App() {
  const [runState, setRunState] = useState(null);
  const [currency, setCurrency] = useState("");
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState("");
  const [samples, setSamples] = useState([]);
  const [health, setHealth] = useState(null);

  useEffect(() => {
    checkBackendHealth().then(setHealth).catch(() => setHealth(null));
    fetchSamples().then(setSamples).catch(() => setSamples([]));
  }, []);

  const handleStartRun = async (payload) => {
    setError("");
    setIsLoading(true);
    try {
      const data = await startScoutRun(payload);
      setRunState(data);
    } catch (err) {
      setError(err?.response?.data?.detail || err.message || "Failed to start scout run.");
    } finally {
      setIsLoading(false);
    }
  };

  const handleResumeRun = async (resumePayload) => {
    if (!runState?.thread_id) return;
    setError("");
    setIsLoading(true);
    try {
      const data = await resumeScoutRun(runState.thread_id, resumePayload);
      setRunState(data);
    } catch (err) {
      setError(err?.response?.data?.detail || err.message || "Failed to resume run.");
    } finally {
      setIsLoading(false);
    }
  };

  const handleLoadSample = (sample) => {
    setError("");
    setRunState({
      thread_id: `sample-${sample.id}`,
      status: "completed",
      brief_json: sample.brief_json,
      brief_markdown: sample.brief_markdown,
      stats: sample.stats,
    });
  };

  return (
    <div className="min-h-screen flex flex-col">
      <header className="bg-white border-b border-slate-200 sticky top-0 z-10">
        <div className="max-w-6xl mx-auto px-4 sm:px-6 py-4 flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            <div className="w-9 h-9 rounded-xl bg-brand-600 text-white flex items-center justify-center font-bold">
              TS
            </div>
            <div>
              <h1 className="text-lg font-bold text-slate-900 leading-tight">
                Talent Market Scout Agent
              </h1>
              <p className="text-xs text-slate-500">
                LangGraph HITL · Adzuna Live Jobs · Google Gemini
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {health && (
              <span className="inline-flex items-center gap-1.5 text-xs px-2.5 py-1 rounded-full bg-slate-100 text-slate-700">
                <Activity className="w-3.5 h-3.5 text-emerald-600" />
                API Ready
              </span>
            )}
            {samples.map((s) => (
              <button
                key={s.id}
                type="button"
                onClick={() => handleLoadSample(s)}
                className="inline-flex items-center gap-1.5 text-xs font-medium px-3 py-1.5 rounded-lg border border-slate-200 hover:bg-slate-50 text-slate-700"
              >
                <BookOpen className="w-3.5 h-3.5 text-brand-600" />
                Sample: {s.id.replace(/_/g, " ")}
              </button>
            ))}
          </div>
        </div>
      </header>

      <main className="max-w-6xl w-full mx-auto px-4 sm:px-6 py-8 space-y-6 flex-1">
        <RequestForm
          onSubmit={handleStartRun}
          isLoading={isLoading}
          currencyValue={currency}
          onCurrencyChange={setCurrency}
        />

        {/* Status Bar */}
        {runState && (
          <div className="flex items-center justify-between px-4 py-2.5 rounded-xl bg-white border border-slate-200 text-xs text-slate-600">
            <div className="flex items-center gap-2">
              {runState.status === "interrupted" ? (
                <>
                  <Clock className="w-4 h-4 text-amber-600" />
                  <span className="font-medium text-amber-800">
                    Paused at LangGraph interrupt() — waiting for user input
                  </span>
                </>
              ) : (
                <>
                  <CheckCircle2 className="w-4 h-4 text-emerald-600" />
                  <span className="font-medium text-emerald-800">Market brief completed</span>
                </>
              )}
            </div>
            <span className="font-mono text-slate-400">thread_id: {runState.thread_id}</span>
          </div>
        )}

        {error && (
          <div className="flex items-start gap-3 p-4 rounded-xl bg-rose-50 border border-rose-200 text-rose-800 text-sm">
            <AlertCircle className="w-5 h-5 shrink-0 mt-0.5" />
            <div>{error}</div>
          </div>
        )}

        {runState?.status === "interrupted" && runState.interrupt && (
          <InterruptPanel
            interrupt={runState.interrupt}
            threadId={runState.thread_id}
            currency={currency}
            onResume={handleResumeRun}
            isLoading={isLoading}
          />
        )}

        {runState?.status === "completed" && runState.brief_json && (
          <BriefReport
            brief={runState.brief_json}
            markdown={runState.brief_markdown}
            stats={runState.stats}
          />
        )}
      </main>
    </div>
  );
}
