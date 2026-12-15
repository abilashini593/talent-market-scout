import React, { useState } from "react";
import { Briefcase, MapPin, Play, Sparkles, SlidersHorizontal } from "lucide-react";

const PRESETS = [
  {
    label: "Clear: Data Analyst, Bangalore",
    role: "Data Analyst",
    location: "Bangalore",
    seniority: "Mid-level",
    work_mode: "hybrid",
    currency: "INR",
  },
  {
    label: "Ambiguous: Engineer, Texas",
    role: "Engineer",
    location: "Texas",
    seniority: "",
    work_mode: "",
    currency: "USD",
  },
];

export default function RequestForm({ onSubmit, isLoading, currencyValue, onCurrencyChange }) {
  const [role, setRole] = useState("Data Analyst");
  const [location, setLocation] = useState("Bangalore");
  const [seniority, setSeniority] = useState("");
  const [workMode, setWorkMode] = useState("");
  const [localCurrency, setLocalCurrency] = useState("");
  const currency = currencyValue !== undefined ? currencyValue : localCurrency;
  const setCurrency = (val) => {
    setLocalCurrency(val);
    if (onCurrencyChange) onCurrencyChange(val);
  };
  const [requirePlanApproval, setRequirePlanApproval] = useState(false);

  const applyPreset = (preset) => {
    setRole(preset.role);
    setLocation(preset.location);
    setSeniority(preset.seniority);
    setWorkMode(preset.work_mode);
    setCurrency(preset.currency);
  };

  const handleSubmit = (e) => {
    e.preventDefault();
    if (!role.trim() || !location.trim()) return;
    onSubmit({
      role: role.trim(),
      location: location.trim(),
      seniority: seniority.trim() || null,
      work_mode: workMode || null,
      currency: currency.trim().toUpperCase() || null,
      user_id: "default-csm",
      require_plan_approval: requirePlanApproval,
    });
  };

  return (
    <form onSubmit={handleSubmit} className="bg-white rounded-2xl border border-slate-200 shadow-sm p-6 space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold text-slate-900">New Hiring Request</h2>
          <p className="text-sm text-slate-500">
            Enter a role and location to generate an evidence-backed talent market brief.
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          {PRESETS.map((preset) => (
            <button
              key={preset.label}
              type="button"
              onClick={() => applyPreset(preset)}
              className="inline-flex items-center gap-1.5 text-xs font-medium px-3 py-1.5 rounded-full bg-slate-100 hover:bg-brand-50 text-slate-700 hover:text-brand-700 transition"
            >
              <Sparkles className="w-3.5 h-3.5" />
              {preset.label}
            </button>
          ))}
        </div>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-5 gap-4">
        <div className="lg:col-span-2">
          <label className="block text-xs font-medium text-slate-600 mb-1">Role *</label>
          <div className="relative">
            <Briefcase className="w-4 h-4 text-slate-400 absolute left-3 top-3" />
            <input
              type="text"
              required
              value={role}
              onChange={(e) => setRole(e.target.value)}
              placeholder="e.g., Data Analyst, Engineer"
              className="w-full pl-9 pr-3 py-2 text-sm border border-slate-300 rounded-lg focus:ring-2 focus:ring-brand-600 focus:border-brand-600 outline-none"
            />
          </div>
        </div>

        <div className="lg:col-span-2">
          <label className="block text-xs font-medium text-slate-600 mb-1">Location *</label>
          <div className="relative">
            <MapPin className="w-4 h-4 text-slate-400 absolute left-3 top-3" />
            <input
              type="text"
              required
              value={location}
              onChange={(e) => setLocation(e.target.value)}
              placeholder="e.g., Bangalore, Texas"
              className="w-full pl-9 pr-3 py-2 text-sm border border-slate-300 rounded-lg focus:ring-2 focus:ring-brand-600 focus:border-brand-600 outline-none"
            />
          </div>
        </div>

        <div>
          <label className="block text-xs font-medium text-slate-600 mb-1">Currency (optional)</label>
          <input
            type="text"
            maxLength={3}
            value={currency}
            onChange={(e) => setCurrency(e.target.value.toUpperCase())}
            placeholder="Auto (INR/USD)"
            className="w-full px-3 py-2 text-sm border border-slate-300 rounded-lg focus:ring-2 focus:ring-brand-600 focus:border-brand-600 outline-none uppercase"
          />
        </div>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-3 gap-4 items-end">
        <div>
          <label className="block text-xs font-medium text-slate-600 mb-1">Seniority (optional)</label>
          <input
            type="text"
            value={seniority}
            onChange={(e) => setSeniority(e.target.value)}
            placeholder="e.g., Junior, Mid-level, Senior"
            className="w-full px-3 py-2 text-sm border border-slate-300 rounded-lg focus:ring-2 focus:ring-brand-600 focus:border-brand-600 outline-none"
          />
        </div>

        <div>
          <label className="block text-xs font-medium text-slate-600 mb-1">Work Mode (optional)</label>
          <select
            value={workMode}
            onChange={(e) => setWorkMode(e.target.value)}
            className="w-full px-3 py-2 text-sm border border-slate-300 rounded-lg bg-white focus:ring-2 focus:ring-brand-600 focus:border-brand-600 outline-none"
          >
            <option value="">Any / Unspecified</option>
            <option value="remote">Remote</option>
            <option value="hybrid">Hybrid</option>
            <option value="onsite">On-site</option>
          </select>
        </div>

        <div className="flex items-center justify-between gap-4">
          <label className="inline-flex items-center gap-2 text-xs text-slate-600 cursor-pointer select-none">
            <input
              type="checkbox"
              checked={requirePlanApproval}
              onChange={(e) => setRequirePlanApproval(e.target.checked)}
              className="rounded border-slate-300 text-brand-600 focus:ring-brand-600"
            />
            <SlidersHorizontal className="w-3.5 h-3.5 text-slate-400" />
            Review search plan before fetching
          </label>

          <button
            type="submit"
            disabled={isLoading}
            className="inline-flex items-center gap-2 px-5 py-2.5 rounded-xl bg-brand-600 hover:bg-brand-700 disabled:opacity-60 text-white text-sm font-semibold shadow-sm transition shrink-0"
          >
            <Play className="w-4 h-4" />
            {isLoading ? "Scouting..." : "Run Scout Agent"}
          </button>
        </div>
      </div>
    </form>
  );
}
