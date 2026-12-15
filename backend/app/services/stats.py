"""Deterministic Python market statistics, salary verification, confidence & outlook rules."""

import hashlib
import re
import statistics
from collections import Counter
from datetime import datetime, timezone
from typing import Any, Optional

from app.schemas.brief import (
    ConfidenceLevel,
    HiringOutlook,
    Insight,
    MarketBrief,
    QualitativeBriefDraft,
    Recommendation,
    RunNotes,
)

# Canonical skill alias table (case-insensitive)
SKILL_ALIASES: dict[str, str] = {
    "postgres": "PostgreSQL",
    "postgresql": "PostgreSQL",
    "psql": "PostgreSQL",
    "mysql": "MySQL",
    "mssql": "SQL Server",
    "ms sql": "SQL Server",
    "sql server": "SQL Server",
    "tsql": "T-SQL",
    "t-sql": "T-SQL",
    "k8s": "Kubernetes",
    "kubernetes": "Kubernetes",
    "js": "JavaScript",
    "javascript": "JavaScript",
    "ecmascript": "JavaScript",
    "ts": "TypeScript",
    "typescript": "TypeScript",
    "py": "Python",
    "python": "Python",
    "aws": "AWS",
    "amazon web services": "AWS",
    "gcp": "GCP",
    "google cloud": "GCP",
    "google cloud platform": "GCP",
    "azure": "Azure",
    "microsoft azure": "Azure",
    "powerbi": "Power BI",
    "power bi": "Power BI",
    "ms excel": "Excel",
    "microsoft excel": "Excel",
    "excel": "Excel",
    "tableau": "Tableau",
    "ml": "Machine Learning",
    "machine learning": "Machine Learning",
    "ai": "AI",
    "nlp": "NLP",
    "natural language processing": "NLP",
    "ci/cd": "CI/CD",
    "cicd": "CI/CD",
    "reactjs": "React",
    "react.js": "React",
    "react": "React",
    "nodejs": "Node.js",
    "node.js": "Node.js",
    "node": "Node.js",
    "fastapi": "FastAPI",
    "django": "Django",
    "flask": "Flask",
    "docker": "Docker",
    "terraform": "Terraform",
    "git": "Git",
    "spark": "Apache Spark",
    "pyspark": "PySpark",
    "snowflake": "Snowflake",
    "databricks": "Databricks",
    "dbt": "dbt",
    "airflow": "Apache Airflow",
    "apache airflow": "Apache Airflow",
    "sql": "SQL",
    "nosql": "NoSQL",
    "mongodb": "MongoDB",
    "redis": "Redis",
    "graphql": "GraphQL",
    "rest api": "REST APIs",
    "rest apis": "REST APIs",
    "restful": "REST APIs",
    "java": "Java",
    "c++": "C++",
    "c#": "C#",
    "golang": "Go",
    "go": "Go",
    "r": "R",
    "sas": "SAS",
    "looker": "Looker",
    "etl": "ETL",
    "pandas": "Pandas",
    "numpy": "NumPy",
    "scikit-learn": "Scikit-learn",
    "sklearn": "Scikit-learn",
    "pytorch": "PyTorch",
    "tensorflow": "TensorFlow",
    "langchain": "LangChain",
    "llm": "LLMs",
    "llms": "LLMs",
}

ANNUAL_PATTERNS = re.compile(
    r"\b(per\s+annum|p\.?\s*a\.?|per\s+year|/\s*yr|/\s*year|annually|annual\s+salary|a\s+year)\b",
    re.IGNORECASE,
)
MONTHLY_PATTERNS = re.compile(
    r"\b(per\s+month|/\s*mo|/\s*month|monthly|a\s+month|per\s+mensem)\b",
    re.IGNORECASE,
)
HOURLY_PATTERNS = re.compile(
    r"\b(per\s+hour|/\s*hr|/\s*hour|hourly|an\s+hour)\b",
    re.IGNORECASE,
)


def canonicalize_skill(raw_skill: str) -> str:
    """Merge known spelling variants while preserving clean casing for others."""
    cleaned = re.sub(r"\s+", " ", (raw_skill or "").strip())
    if not cleaned:
        return ""
    alias = SKILL_ALIASES.get(cleaned.lower())
    if alias:
        return alias
    return cleaned


def deduplicate_postings(postings: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Deterministically remove duplicate postings by ID and normalized signature."""
    seen_ids: set[str] = set()
    seen_signatures: set[str] = set()
    deduped: list[dict[str, Any]] = []

    for p in postings:
        pid = str(p.get("id") or "").strip()
        if pid and pid in seen_ids:
            continue

        norm_title = re.sub(r"\s+", " ", (p.get("title") or "").strip().lower())
        norm_company = re.sub(r"\s+", " ", (p.get("company") or "").strip().lower())
        norm_loc = re.sub(r"\s+", " ", (p.get("location") or "").strip().lower())
        desc_prefix = re.sub(r"\s+", " ", (p.get("description") or "").strip().lower())[:120]
        sig_input = f"{norm_title}|{norm_company}|{norm_loc}|{desc_prefix}"
        sig = hashlib.sha1(sig_input.encode("utf-8")).hexdigest()

        if sig in seen_signatures:
            continue

        if pid:
            seen_ids.add(pid)
        seen_signatures.add(sig)
        deduped.append(p)

    return deduped


def detect_explicit_salary_period(posting: dict[str, Any]) -> Optional[str]:
    """Verify salary period strictly from explicit metadata or explicit textual cues.

    Never infers period from numeric salary magnitude. Returns 'annual', 'monthly',
    'hourly', or None if unverifiable or conflicting.
    """
    explicit_meta = str(posting.get("salary_period") or "").strip().lower()
    if explicit_meta in {"annual", "yearly", "year", "per_annum"}:
        return "annual"
    if explicit_meta in {"monthly", "month", "per_month"}:
        return "monthly"
    if explicit_meta in {"hourly", "hour", "per_hour"}:
        return "hourly"

    text = f"{posting.get('title', '')} {posting.get('description', '')} {posting.get('contract_time', '')}"
    has_annual = bool(ANNUAL_PATTERNS.search(text))
    has_monthly = bool(MONTHLY_PATTERNS.search(text))
    has_hourly = bool(HOURLY_PATTERNS.search(text))

    matched = [
        label
        for label, flag in (("annual", has_annual), ("monthly", has_monthly), ("hourly", has_hourly))
        if flag
    ]
    if len(matched) == 1:
        return matched[0]
    # Zero cues or conflicting cues -> unverifiable
    return None


def _percentile(sorted_vals: list[float], pct: float) -> float:
    """Linear-interpolated percentile on a non-empty sorted list."""
    if len(sorted_vals) == 1:
        return float(sorted_vals[0])
    k = (len(sorted_vals) - 1) * pct
    f = int(k)
    c = min(f + 1, len(sorted_vals) - 1)
    if f == c:
        return float(sorted_vals[f])
    return float(sorted_vals[f] + (sorted_vals[c] - sorted_vals[f]) * (k - f))


def compute_demand_confidence(n: int, retry_count: int) -> ConfidenceLevel:
    """Strict precedence: Low -> Medium -> High."""
    if n < 10:
        return "Low"
    if n < 25 or retry_count > 0:
        return "Medium"
    return "High"


def compute_pay_confidence(n_disclosed: int, n: int, retry_count: int) -> ConfidenceLevel:
    """Strict precedence for compensation insights: Low -> Medium -> High."""
    if n_disclosed < 4 or n < 10:
        return "Low"
    if n_disclosed < 10 or n < 25 or retry_count > 0:
        return "Medium"
    return "High"


def compute_hiring_outlook(stats: dict[str, Any]) -> tuple[HiringOutlook, str]:
    """Deterministic post-fetch hiring outlook decision rules and Python-rendered reason."""
    n = int(stats["total_relevant_postings"])
    n_disclosed = int(stats["employer_disclosed_salary_count"])
    unique_employers = int(stats["unique_employers"])
    recent_7d_share = float(stats["recent_7d_share"])
    top_skill_conc = float(stats["top_skill_concentration"])
    iqr_ratio: Optional[float] = stats.get("iqr_ratio")
    retry_count = int(stats.get("search_retries_used", 0))

    if n < 10:
        return (
            "Hard to fill",
            f"Thin active supply with {n} relevant postings across {unique_employers} employers "
            f"(after {retry_count} search retries); expect longer sourcing cycles.",
        )

    if n >= 25 and recent_7d_share >= 0.40 and top_skill_conc >= 0.60:
        return (
            "Hard to fill",
            f"High urgency ({round(recent_7d_share * 100, 1)}% of {n} postings added in 7 days) "
            f"paired with tight skill concentration ({round(top_skill_conc * 100, 1)}% requiring the top skill).",
        )

    if n >= 15 and iqr_ratio is not None and iqr_ratio >= 0.55:
        return (
            "Hard to fill",
            f"Wide compensation spread (IQR/median={iqr_ratio:.2f} across {n_disclosed} disclosed postings) "
            f"signals scarce specialized talent and premium pay variability.",
        )

    if n >= 10 and recent_7d_share < 0.30 and top_skill_conc < 0.55:
        return (
            "Favourable",
            f"Steady hiring pace ({round(recent_7d_share * 100, 1)}% posted in last 7 days across "
            f"{n} postings and {unique_employers} employers) without extreme skill bottlenecks.",
        )

    return (
        "Competitive",
        f"{unique_employers} employers actively hiring across {n} postings "
        f"({round(recent_7d_share * 100, 1)}% posted in 7 days; {stats['disclosure_rate_pct']}% pay disclosure); "
        f"competitive pay and crisp JD positioning matter.",
    )


def compute_deterministic_stats(
    relevant_postings: list[dict[str, Any]],
    per_posting_skills: dict[str, list[str]],
    target_currency: str,
    retry_count: int = 0,
    fx_rates: Optional[dict[str, dict[str, Any]]] = None,
    now: Optional[datetime] = None,
) -> dict[str, Any]:
    """Compute all market numbers deterministically from verified relevant postings."""
    now_dt = now or datetime.now(timezone.utc)
    fx_rates = fx_rates or {}
    target_curr = (target_currency or "USD").strip().upper()

    n = len(relevant_postings)
    recency_buckets = {"last_24h": 0, "last_7d": 0, "last_30d": 0, "older_than_30d": 0, "unknown": 0}
    employer_counter: Counter[str] = Counter()
    skill_counter: Counter[str] = Counter()

    predicted_salary_count = 0
    no_salary_count = 0
    excluded_unverifiable_period_count = 0
    excluded_fx_unavailable_count = 0
    disclosed_annual_values: list[float] = []
    used_fx_conversions: dict[str, dict[str, Any]] = {}

    for p in relevant_postings:
        pid = str(p.get("id") or "")
        company = (p.get("company") or "Unknown").strip()
        if company and company.lower() != "unknown":
            employer_counter[company] += 1

        # Recency
        created_raw = p.get("created") or ""
        if created_raw:
            try:
                created_dt = datetime.fromisoformat(created_raw.replace("Z", "+00:00"))
                if created_dt.tzinfo is None:
                    created_dt = created_dt.replace(tzinfo=timezone.utc)
                age_days = (now_dt - created_dt).total_seconds() / 86400.0
                if age_days <= 1.0:
                    recency_buckets["last_24h"] += 1
                elif age_days <= 7.0:
                    recency_buckets["last_7d"] += 1
                elif age_days <= 30.0:
                    recency_buckets["last_30d"] += 1
                else:
                    recency_buckets["older_than_30d"] += 1
            except ValueError:
                recency_buckets["unknown"] += 1
        else:
            recency_buckets["unknown"] += 1

        # Skills: count each canonicalized skill at most once per posting
        raw_skills = per_posting_skills.get(pid, [])
        unique_canonical = {canonicalize_skill(s) for s in raw_skills if canonicalize_skill(s)}
        for skill in unique_canonical:
            skill_counter[skill] += 1

        # Compensation: strictly separate predicted vs employer-disclosed
        is_predicted = str(p.get("salary_is_predicted", "0")).strip().lower() in {"1", "true", "yes"}
        s_min = p.get("salary_min")
        s_max = p.get("salary_max")

        if s_min is None and s_max is None:
            no_salary_count += 1
            continue

        if is_predicted:
            predicted_salary_count += 1
            continue

        period = detect_explicit_salary_period(p)
        if period is None:
            excluded_unverifiable_period_count += 1
            continue

        numeric_vals = [float(v) for v in (s_min, s_max) if v is not None]
        if not numeric_vals or any(v <= 0 for v in numeric_vals):
            excluded_unverifiable_period_count += 1
            continue

        midpoint = sum(numeric_vals) / len(numeric_vals)
        if period == "hourly":
            if midpoint > 500:
                excluded_unverifiable_period_count += 1
                continue
            annual_val = midpoint * 2080.0
        elif period == "monthly":
            if midpoint > 100000:
                excluded_unverifiable_period_count += 1
                continue
            annual_val = midpoint * 12.0
        else:
            annual_val = midpoint

        posting_curr = (p.get("country_currency") or target_curr).strip().upper()
        if posting_curr != target_curr:
            fx_info = fx_rates.get(posting_curr)
            if not fx_info or not fx_info.get("rate"):
                excluded_fx_unavailable_count += 1
                continue
            annual_val = annual_val * float(fx_info["rate"])
            used_fx_conversions[posting_curr] = fx_info

        disclosed_annual_values.append(round(annual_val, 2))

    n_disclosed = len(disclosed_annual_values)
    disclosure_rate_pct = round((n_disclosed / n) * 100.0, 1) if n > 0 else 0.0

    salary_stats: dict[str, Any] = {
        "currency": target_curr,
        "period": "annual",
        "disclosed_count": n_disclosed,
        "min": None,
        "p25": None,
        "median": None,
        "p75": None,
        "max": None,
        "iqr_ratio": None,
    }
    if n_disclosed > 0:
        sorted_sal = sorted(disclosed_annual_values)
        med = float(statistics.median(sorted_sal))
        p25 = _percentile(sorted_sal, 0.25)
        p75 = _percentile(sorted_sal, 0.75)
        iqr_ratio = None
        if n_disclosed >= 4 and med > 0:
            iqr_ratio = round((p75 - p25) / med, 4)
        salary_stats.update(
            {
                "min": round(sorted_sal[0], 2),
                "p25": round(p25, 2),
                "median": round(med, 2),
                "p75": round(p75, 2),
                "max": round(sorted_sal[-1], 2),
                "iqr_ratio": iqr_ratio,
            }
        )

    postings_7d = recency_buckets["last_24h"] + recency_buckets["last_7d"]
    recent_7d_share = (postings_7d / n) if n > 0 else 0.0

    top_employers = [
        {"company": comp, "count": cnt, "share_pct": round((cnt / n) * 100.0, 1) if n > 0 else 0.0}
        for comp, cnt in employer_counter.most_common(8)
    ]
    top_skills = [
        {"skill": sk, "count": cnt, "share_pct": round((cnt / n) * 100.0, 1) if n > 0 else 0.0}
        for sk, cnt in skill_counter.most_common(12)
    ]

    top_skill_conc = (top_skills[0]["count"] / n) if (n > 0 and top_skills) else 0.0
    top_emp_share = (top_employers[0]["count"] / n) if (n > 0 and top_employers) else 0.0

    stats_bundle: dict[str, Any] = {
        "total_relevant_postings": n,
        "unique_employers": len(employer_counter),
        "top_employers": top_employers,
        "top_employer_share": round(top_emp_share, 4),
        "recency": recency_buckets,
        "postings_7d": postings_7d,
        "recent_7d_share": round(recent_7d_share, 4),
        "top_skills": top_skills,
        "top_skill_concentration": round(top_skill_conc, 4),
        "employer_disclosed_salary_count": n_disclosed,
        "predicted_salary_count": predicted_salary_count,
        "no_salary_count": no_salary_count,
        "excluded_unverifiable_period_count": excluded_unverifiable_period_count,
        "excluded_fx_unavailable_count": excluded_fx_unavailable_count,
        "disclosure_rate_pct": disclosure_rate_pct,
        "salary": salary_stats,
        "iqr_ratio": salary_stats["iqr_ratio"],
        "search_retries_used": retry_count,
        "fx_conversions": list(used_fx_conversions.values()),
        "demand_confidence": compute_demand_confidence(n, retry_count),
        "pay_confidence": compute_pay_confidence(n_disclosed, n, retry_count),
    }

    outlook, outlook_reason = compute_hiring_outlook(stats_bundle)
    stats_bundle["hiring_outlook"] = outlook
    stats_bundle["hiring_outlook_reason"] = outlook_reason
    return stats_bundle


def format_currency(amount: Optional[float], currency: str) -> str:
    if amount is None:
        return "N/A"
    return f"{currency} {amount:,.0f}"


def _resolve_insight_confidence(
    base_confidence: ConfidenceLevel,
    sample_size: int,
    denominator: int,
) -> ConfidenceLevel:
    if sample_size == 0 or denominator == 0:
        return "Low"
    return base_confidence


def build_validated_market_brief(
    role: str,
    location: str,
    stats: dict[str, Any],
    draft: QualitativeBriefDraft,
    questions_asked: list[str],
    answers_given: dict[str, str],
    postings_fetched_raw: int,
    postings_after_dedupe: int,
    total_api_calls: int,
    assumptions: list[str],
    api_errors: list[str],
    seniority: Optional[str] = None,
    work_mode: Optional[str] = None,
) -> MarketBrief:
    """Assemble and validate MarketBrief with Python-controlled figures & population checks."""
    n = int(stats["total_relevant_postings"])
    n_disclosed = int(stats["employer_disclosed_salary_count"])
    curr = stats["salary"]["currency"]
    demand_conf: ConfidenceLevel = stats["demand_confidence"]
    pay_conf: ConfidenceLevel = stats["pay_confidence"]

    top_employers_str = (
        ", ".join(f"{e['company']} ({e['count']})" for e in stats["top_employers"][:3])
        if stats["top_employers"]
        else "no named employers available"
    )
    demand_evidence = (
        f"n={n}/{n} relevant postings; {stats['postings_7d']}/{n} posted in last 7 days; "
        f"{stats['unique_employers']} unique employers (top: {top_employers_str})."
        if n > 0
        else "n=0/0 relevant postings found."
    )

    disclosure_evidence = (
        f"n={n_disclosed}/{n} relevant postings ({stats['disclosure_rate_pct']}%) had verified "
        f"employer-disclosed salaries; excluded {stats['predicted_salary_count']} predicted, "
        f"{stats['excluded_unverifiable_period_count']} unverifiable-period, and "
        f"{stats['no_salary_count']} salary-omitted postings."
    )

    if n_disclosed > 0:
        sal = stats["salary"]
        comp_range_evidence = (
            f"n={n_disclosed}/{n_disclosed} employer-disclosed, period-verified postings in {curr} (annualized): "
            f"median {format_currency(sal['median'], curr)}, "
            f"middle 50% (P25-P75) {format_currency(sal['p25'], curr)} - {format_currency(sal['p75'], curr)}."
        )
        salary_band_str = (
            f"{format_currency(sal['p25'], curr)} - {format_currency(sal['p75'], curr)} / year "
            f"(median {format_currency(sal['median'], curr)})"
        )
    else:
        comp_range_evidence = (
            f"n=0/0 employer-disclosed, period-verified postings in {curr}; "
            f"compensation percentiles cannot be computed reliably."
        )
        salary_band_str = f"Insufficient verified employer-disclosed data in {curr}"

    top_skills_list = stats["top_skills"][:5]
    if top_skills_list:
        lead_skill = top_skills_list[0]
        skills_str = ", ".join(f"{s['skill']} ({s['count']}/{n})" for s in top_skills_list)
        skills_evidence = (
            f"Top skill '{lead_skill['skill']}' appears in n={lead_skill['count']}/{n} "
            f"relevant postings ({lead_skill['share_pct']}%); leaders: {skills_str}."
        )
        skills_sample = lead_skill["count"]
    else:
        skills_evidence = f"n=0/{n} relevant postings yielded extractable skills."
        skills_sample = 0

    insights = [
        Insight(
            title="Market Demand & Employer Activity",
            category="demand",
            finding=f"{demand_evidence} {draft.demand_interpretation}".strip(),
            confidence=_resolve_insight_confidence(demand_conf, n, n),
            sample_size=n,
            denominator=n,
            population_label="relevant postings",
            evidence_summary=demand_evidence,
        ),
        Insight(
            title="Employer Pay Disclosure Coverage",
            category="compensation",
            finding=f"{disclosure_evidence} {draft.pay_disclosure_interpretation}".strip(),
            confidence=_resolve_insight_confidence(pay_conf, n_disclosed, n),
            sample_size=n_disclosed,
            denominator=n,
            population_label="relevant postings",
            evidence_summary=disclosure_evidence,
        ),
        Insight(
            title="Verified Compensation Range (Annualized)",
            category="compensation",
            finding=f"{comp_range_evidence} {draft.compensation_range_interpretation}".strip(),
            confidence=_resolve_insight_confidence(pay_conf, n_disclosed, n_disclosed),
            sample_size=n_disclosed,
            denominator=n_disclosed,
            population_label="employer-disclosed, period-verified postings",
            evidence_summary=comp_range_evidence,
        ),
        Insight(
            title="Most Requested Skills",
            category="skills",
            finding=f"{skills_evidence} {draft.skills_interpretation}".strip(),
            confidence=_resolve_insight_confidence(demand_conf, skills_sample, n),
            sample_size=skills_sample,
            denominator=n,
            population_label="relevant postings",
            evidence_summary=skills_evidence,
        ),
    ]

    top_skill_names = [s["skill"] for s in top_skills_list]

    run_notes = RunNotes(
        seniority=seniority,
        work_mode=work_mode,
        questions_asked=questions_asked,
        answers_given=answers_given,
        postings_fetched_raw=postings_fetched_raw,
        postings_after_dedupe=postings_after_dedupe,
        postings_analysed_relevant=n,
        employer_disclosed_salary_count=n_disclosed,
        predicted_salary_count=int(stats["predicted_salary_count"]),
        excluded_unverifiable_period_count=int(stats["excluded_unverifiable_period_count"]),
        no_salary_count=int(stats.get("no_salary_count", 0)),
        search_retries_used=int(stats["search_retries_used"]),
        total_api_calls=total_api_calls,
        assumptions=assumptions,
        fx_conversions=stats.get("fx_conversions", []),
        api_errors=api_errors,
    )

    scope_parts = [p.strip() for p in (seniority, role) if p and p.strip()]
    role_scope = " ".join(scope_parts) if scope_parts else role
    if work_mode and work_mode.strip():
        role_scope = f"{role_scope} ({work_mode.strip()})"

    summary_text = (
        f"Analysed {n} relevant postings for {role_scope} in {location} "
        f"({n_disclosed} with verified employer-disclosed pay). {draft.summary_narrative}"
    ).strip()

    return MarketBrief(
        role=role,
        location=location,
        summary=summary_text,
        insights=insights,
        recommendations=Recommendation(
            suggested_job_title=draft.suggested_job_title,
            salary_band=salary_band_str,
            top_skills_to_lead=top_skill_names,
            sourcing_strategy_note=draft.sourcing_strategy_note,
        ),
        hiring_outlook=stats["hiring_outlook"],
        hiring_outlook_reason=stats["hiring_outlook_reason"],
        run_notes=run_notes,
    )