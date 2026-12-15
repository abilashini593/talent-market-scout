import React from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

export default function MarketCharts({ stats }) {
  if (!stats) return null;

  const skillsData = (stats.top_skills || []).slice(0, 8);
  const employersData = (stats.top_employers || []).slice(0, 6);
  const salary = stats.salary || {};
  const recency = stats.recency || {};

  const salaryQuartiles =
    salary.disclosed_count > 0
      ? [
          { label: "Min", value: salary.min },
          { label: "P25", value: salary.p25 },
          { label: "Median", value: salary.median },
          { label: "P75", value: salary.p75 },
          { label: "Max", value: salary.max },
        ]
      : [];

  const recencyData = [
    { window: "<= 24h", count: recency.last_24h || 0 },
    { window: "2-7d", count: recency.last_7d || 0 },
    { window: "8-30d", count: recency.last_30d || 0 },
    { window: "> 30d", count: recency.older_than_30d || 0 },
  ];

  return (
    <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
      {/* Top Skills Chart */}
      <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-sm">
        <h3 className="text-sm font-semibold text-slate-900 mb-1">Top Requested Skills</h3>
        <p className="text-xs text-slate-500 mb-4">
          Counted once per relevant posting (n = {stats.total_relevant_postings})
        </p>
        {skillsData.length > 0 ? (
          <div className="h-64">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={skillsData} layout="vertical" margin={{ left: 20, right: 20 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                <XAxis type="number" allowDecimals={false} tick={{ fontSize: 12 }} />
                <YAxis type="category" dataKey="skill" width={105} tick={{ fontSize: 12 }} />
                <Tooltip formatter={(val) => [`${val} postings`, "Mentions"]} />
                <Bar dataKey="count" fill="#4f46e5" radius={[0, 6, 6, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        ) : (
          <p className="text-sm text-slate-400 py-12 text-center">No skill mentions extracted.</p>
        )}
      </div>

      {/* Top Hiring Employers Chart */}
      <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-sm">
        <h3 className="text-sm font-semibold text-slate-900 mb-1">Top Hiring Employers</h3>
        <p className="text-xs text-slate-500 mb-4">
          {stats.unique_employers} unique named employers across relevant postings
        </p>
        {employersData.length > 0 ? (
          <div className="h-64">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={employersData} layout="vertical" margin={{ left: 20, right: 20 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                <XAxis type="number" allowDecimals={false} tick={{ fontSize: 12 }} />
                <YAxis type="category" dataKey="company" width={125} tick={{ fontSize: 12 }} />
                <Tooltip formatter={(val) => [`${val} postings`, "Openings"]} />
                <Bar dataKey="count" fill="#0ea5e9" radius={[0, 6, 6, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        ) : (
          <p className="text-sm text-slate-400 py-12 text-center">No named employers available.</p>
        )}
      </div>

      {/* Verified Compensation Distribution */}
      <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-sm">
        <h3 className="text-sm font-semibold text-slate-900 mb-1">
          Employer-Disclosed Salary Distribution ({salary.currency || "N/A"})
        </h3>
        <p className="text-xs text-slate-500 mb-4">
          Annualized across n = {salary.disclosed_count || 0} period-verified employer-disclosed records
        </p>
        {salaryQuartiles.length > 0 ? (
          <div className="h-56">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={salaryQuartiles}>
                <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                <XAxis dataKey="label" tick={{ fontSize: 12 }} />
                <YAxis tick={{ fontSize: 11 }} />
                <Tooltip
                  formatter={(val) => [
                    `${salary.currency} ${Number(val).toLocaleString()}`,
                    "Annualized",
                  ]}
                />
                <Bar dataKey="value" fill="#10b981" radius={[6, 6, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        ) : (
          <div className="h-56 flex items-center justify-center text-sm text-slate-400 text-center px-6">
            No employer-disclosed, period-verified salary records available for percentiles.
          </div>
        )}
      </div>

      {/* Posting Recency Breakdown */}
      <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-sm">
        <h3 className="text-sm font-semibold text-slate-900 mb-1">Posting Recency Distribution</h3>
        <p className="text-xs text-slate-500 mb-4">
          {stats.postings_7d} of {stats.total_relevant_postings} postings created within last 7 days
        </p>
        <div className="h-56">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={recencyData}>
              <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
              <XAxis dataKey="window" tick={{ fontSize: 12 }} />
              <YAxis allowDecimals={false} tick={{ fontSize: 12 }} />
              <Tooltip formatter={(val) => [`${val} postings`, "Volume"]} />
              <Bar dataKey="count" fill="#8b5cf6" radius={[6, 6, 0, 0]} />
            </BarChart>
          </ResponsiveContainer>
        </div>
      </div>
    </div>
  );
}
