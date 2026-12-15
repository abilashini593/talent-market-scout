"""Render a validated MarketBrief into clean, client-ready Markdown."""

from app.schemas.brief import MarketBrief


def render_brief_markdown(brief: MarketBrief) -> str:
    """Convert a structured MarketBrief Pydantic object to readable Markdown."""
    lines: list[str] = [
        f"# Talent Market Brief: {brief.role} — {brief.location}",
        "",
        f"**Hiring Outlook:** `{brief.hiring_outlook}` — {brief.hiring_outlook_reason}",
        "",
        "## Executive Summary",
        brief.summary,
        "",
        "## Evidence-Backed Insights",
    ]

    for ins in brief.insights:
        lines.append(
            f"- **{ins.title}** (`{ins.confidence}` confidence | "
            f"`n={ins.sample_size}/{ins.denominator}` {ins.population_label}): {ins.finding}"
        )

    lines.extend(
        [
            "",
            "## Recommendations",
            f"- **Suggested Job Title:** {brief.recommendations.suggested_job_title}",
            f"- **Recommended Salary Band:** {brief.recommendations.salary_band}",
            (
                "- **Top Skills to Lead With:** "
                + (", ".join(brief.recommendations.top_skills_to_lead) or "N/A")
            ),
            f"- **Sourcing Note:** {brief.recommendations.sourcing_strategy_note}",
            "",
            "## Run Notes & Audit Trail",
            f"- **Postings Fetched (Raw / Deduplicated / Relevant):** "
            f"{brief.run_notes.postings_fetched_raw} / "
            f"{brief.run_notes.postings_after_dedupe} / "
            f"{brief.run_notes.postings_analysed_relevant}",
            f"- **Salary Records:** {brief.run_notes.employer_disclosed_salary_count} employer-disclosed & period-verified | "
            f"{brief.run_notes.predicted_salary_count} predicted (excluded) | "
            f"{brief.run_notes.excluded_unverifiable_period_count} unverifiable period (excluded) | "
            f"{brief.run_notes.no_salary_count} salary-omitted (excluded)",
            f"- **Search Retries / Total API Calls:** "
            f"{brief.run_notes.search_retries_used} / {brief.run_notes.total_api_calls}",
        ]
    )

    if brief.run_notes.questions_asked:
        lines.append("- **Clarifying Q&A:**")
        for idx, q in enumerate(brief.run_notes.questions_asked, start=1):
            ans = brief.run_notes.answers_given.get(q) or brief.run_notes.answers_given.get(f"q{idx}", "No answer provided")
            lines.append(f"  - Q{idx}: {q} -> *{ans}*")
    else:
        lines.append("- **Clarifying Q&A:** Request was clear; Step 2 pause skipped.")

    if brief.run_notes.assumptions:
        lines.append("- **Assumptions:** " + "; ".join(brief.run_notes.assumptions))

    if brief.run_notes.fx_conversions:
        fx_parts = [
            f"{fx['from_currency']}->{fx['to_currency']} @ {fx['rate']} ({fx['date']}, {fx['source']})"
            for fx in brief.run_notes.fx_conversions
        ]
        lines.append("- **FX Conversions:** " + "; ".join(fx_parts))

    if brief.run_notes.api_errors:
        lines.append("- **API Notices:** " + "; ".join(brief.run_notes.api_errors))

    lines.append("")
    return "\n".join(lines)