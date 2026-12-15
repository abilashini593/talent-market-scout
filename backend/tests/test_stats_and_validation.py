"""Tests for deterministic statistics, salary verification, confidence precedence, and Pydantic validation."""

from datetime import datetime, timedelta, timezone
import pytest
from pydantic import ValidationError

from app.schemas.brief import Insight, QualitativeBriefDraft
from app.services.stats import (
    build_validated_market_brief,
    canonicalize_skill,
    compute_demand_confidence,
    compute_deterministic_stats,
    compute_hiring_outlook,
    compute_pay_confidence,
    deduplicate_postings,
    detect_explicit_salary_period,
)


def test_deduplicate_postings_by_id_and_signature():
    postings = [
        {"id": "101", "title": "Data Analyst", "company": "Acme Corp", "location": "Bangalore", "description": "SQL and Python required."},
        {"id": "101", "title": "Data Analyst", "company": "Acme Corp", "location": "Bangalore", "description": "SQL and Python required."},
        {"id": "202", "title": " Data  Analyst ", "company": "ACME Corp", "location": "bangalore", "description": "SQL and Python required."},
        {"id": "303", "title": "BI Analyst", "company": "Beta Inc", "location": "Bangalore", "description": "Tableau and SQL."},
    ]
    deduped = deduplicate_postings(postings)
    assert len(deduped) == 2
    assert [p["id"] for p in deduped] == ["101", "303"]


def test_explicit_salary_period_no_numeric_heuristics():
    # No period metadata or text -> must be excluded (None) even if value looks annual
    assert detect_explicit_salary_period({"title": "Engineer", "description": "Great role", "salary_min": 120000}) is None
    # Explicit annual text -> annual even if numeric value is small (no <250 heuristic)
    assert detect_explicit_salary_period({"title": "Analyst", "description": "Compensation 12 LPA per annum"}) == "annual"
    # Explicit monthly text -> monthly
    assert detect_explicit_salary_period({"title": "Analyst", "description": "Stipend paid per month"}) == "monthly"
    # Explicit hourly text -> hourly
    assert detect_explicit_salary_period({"title": "Contractor", "description": "Rate $65/hr"}) == "hourly"
    # Conflicting cues -> excluded (None)
    assert detect_explicit_salary_period({"title": "Analyst", "description": "Base per annum plus hourly overtime rate"}) is None


def test_predicted_vs_disclosed_and_iqr_guard():
    now = datetime(2026, 12, 12, 12, 0, tzinfo=timezone.utc)
    recent = (now - timedelta(days=2)).isoformat()

    postings = [
        # 1. Predicted salary -> MUST NOT count as employer-disclosed
        {"id": "1", "company": "CompA", "created": recent, "salary_min": 90000, "salary_max": 110000, "salary_is_predicted": "1", "description": "per annum", "country_currency": "USD"},
        # 2. Disclosed but unverifiable period -> excluded
        {"id": "2", "company": "CompB", "created": recent, "salary_min": 80000, "salary_max": 90000, "salary_is_predicted": "0", "description": "Great benefits", "country_currency": "USD"},
        # 3. No salary
        {"id": "3", "company": "CompC", "created": recent, "salary_min": None, "salary_max": None, "salary_is_predicted": "0", "description": "SQL", "country_currency": "USD"},
        # 4-7. Four verified employer-disclosed records (including monthly and hourly)
        {"id": "4", "company": "CompD", "created": recent, "salary_min": 100000, "salary_max": 120000, "salary_is_predicted": "0", "description": "Salary per year", "country_currency": "USD"},
        {"id": "5", "company": "CompE", "created": recent, "salary_min": 10000, "salary_max": 10000, "salary_is_predicted": "0", "description": "Paid per month", "country_currency": "USD"},  # 120,000/yr
        {"id": "6", "company": "CompF", "created": recent, "salary_min": 50, "salary_max": 50, "salary_is_predicted": "0", "description": "Rate per hour", "country_currency": "USD"},  # 104,000/yr
        {"id": "7", "company": "CompG", "created": recent, "salary_min": 130000, "salary_max": 130000, "salary_is_predicted": "0", "description": "Annual salary", "country_currency": "USD"},
    ]
    skills_map = {p["id"]: ["Postgres", "PostgreSQL", "Python"] for p in postings}

    stats = compute_deterministic_stats(postings, skills_map, target_currency="USD", retry_count=0, now=now)

    assert stats["total_relevant_postings"] == 7
    assert stats["employer_disclosed_salary_count"] == 4
    assert stats["predicted_salary_count"] == 1
    assert stats["excluded_unverifiable_period_count"] == 1
    assert stats["no_salary_count"] == 1
    # Denominator is total_relevant_postings (4 / 7 = 57.1%)
    assert stats["disclosure_rate_pct"] == 57.1
    assert stats["salary"]["median"] == 115000.0
    assert stats["iqr_ratio"] is not None

    # Fewer than 4 disclosed records -> iqr_ratio MUST be None
    stats_few = compute_deterministic_stats(postings[:5], skills_map, target_currency="USD", retry_count=0, now=now)
    assert stats_few["employer_disclosed_salary_count"] == 2
    assert stats_few["iqr_ratio"] is None

    # Skill variant merging & single count per posting
    skill_dict = {s["skill"]: s["count"] for s in stats["top_skills"]}
    assert skill_dict["PostgreSQL"] == 7
    assert "Postgres" not in skill_dict


def test_fx_conversion_recorded_in_stats():
    postings = [
        {"id": "1", "company": "A", "salary_min": 100000, "salary_max": 100000, "salary_is_predicted": "0", "description": "per annum", "country_currency": "EUR"},
    ]
    fx = {"EUR": {"from_currency": "EUR", "to_currency": "USD", "rate": 1.1, "date": "2026-12-10", "source": "Frankfurter API"}}
    stats = compute_deterministic_stats(postings, {"1": ["SQL"]}, target_currency="USD", fx_rates=fx)
    assert stats["salary"]["median"] == 110000.0
    assert len(stats["fx_conversions"]) == 1
    assert stats["fx_conversions"][0]["rate"] == 1.1


def test_confidence_precedence_rules():
    # Low -> Medium -> High strict evaluation order
    assert compute_demand_confidence(n=9, retry_count=0) == "Low"
    assert compute_demand_confidence(n=30, retry_count=1) == "Medium"  # retry downgrade
    assert compute_demand_confidence(n=20, retry_count=0) == "Medium"
    assert compute_demand_confidence(n=25, retry_count=0) == "High"

    assert compute_pay_confidence(n_disclosed=3, n=30, retry_count=0) == "Low"
    assert compute_pay_confidence(n_disclosed=12, n=9, retry_count=0) == "Low"
    assert compute_pay_confidence(n_disclosed=8, n=30, retry_count=0) == "Medium"
    assert compute_pay_confidence(n_disclosed=12, n=30, retry_count=2) == "Medium"
    assert compute_pay_confidence(n_disclosed=10, n=25, retry_count=0) == "High"


def test_hiring_outlook_deterministic_rules():
    # Thin supply (< 10) -> Hard to fill
    outlook_low, _ = compute_hiring_outlook({
        "total_relevant_postings": 6,
        "employer_disclosed_salary_count": 2,
        "unique_employers": 4,
        "recent_7d_share": 0.2,
        "top_skill_concentration": 0.5,
        "disclosure_rate_pct": 33.3,
        "iqr_ratio": None,
        "search_retries_used": 2,
    })
    assert outlook_low == "Hard to fill"

    # Steady, transparent market -> Favourable
    outlook_fav, _ = compute_hiring_outlook({
        "total_relevant_postings": 28,
        "employer_disclosed_salary_count": 12,
        "unique_employers": 15,
        "recent_7d_share": 0.20,
        "top_skill_concentration": 0.45,
        "disclosure_rate_pct": 42.9,
        "iqr_ratio": 0.25,
        "search_retries_used": 0,
    })
    assert outlook_fav == "Favourable"

    # High velocity + high skill concentration -> Hard to fill
    outlook_hard, _ = compute_hiring_outlook({
        "total_relevant_postings": 30,
        "employer_disclosed_salary_count": 10,
        "unique_employers": 12,
        "recent_7d_share": 0.50,
        "top_skill_concentration": 0.70,
        "disclosure_rate_pct": 33.3,
        "iqr_ratio": 0.30,
        "search_retries_used": 0,
    })
    assert outlook_hard == "Hard to fill"


def test_pydantic_insight_population_validation():
    # Valid compensation range insight
    ins = Insight(
        title="Range",
        category="compensation",
        finding="Verified median pay is USD 100,000.",
        confidence="Medium",
        sample_size=5,
        denominator=5,
        population_label="employer-disclosed, period-verified postings",
        evidence_summary="n=5/5 verified",
    )
    assert ins.sample_size == 5

    # Invalid: demand insight cannot use employer-disclosed population_label
    with pytest.raises(ValidationError):
        Insight(
            title="Demand",
            category="demand",
            finding="30 active postings found.",
            confidence="High",
            sample_size=30,
            denominator=30,
            population_label="employer-disclosed, period-verified postings",
            evidence_summary="n=30/30",
        )

    # Invalid: sample_size > denominator
    with pytest.raises(ValidationError):
        Insight(
            title="Demand",
            category="demand",
            finding="Invalid counts.",
            confidence="Low",
            sample_size=12,
            denominator=10,
            population_label="relevant postings",
            evidence_summary="n=12/10",
        )

    # Invalid: compensation range on disclosed postings must have sample_size == denominator
    with pytest.raises(ValidationError):
        Insight(
            title="Range",
            category="compensation",
            finding="Mismatched disclosed sample.",
            confidence="Medium",
            sample_size=4,
            denominator=10,
            population_label="employer-disclosed, period-verified postings",
            evidence_summary="n=4/10",
        )

    # Invalid: zero sample cannot have High confidence
    with pytest.raises(ValidationError):
        Insight(
            title="Empty",
            category="skills",
            finding="Zero skills found.",
            confidence="High",
            sample_size=0,
            denominator=0,
            population_label="relevant postings",
            evidence_summary="n=0/0",
        )


def test_build_validated_market_brief_zero_postings_edge_case():
    stats = compute_deterministic_stats([], {}, target_currency="USD", retry_count=2)
    draft = QualitativeBriefDraft(
        summary_narrative="No active postings were found after broadening search parameters.",
        demand_interpretation="Supply appears sparse or unindexed in this market.",
        pay_disclosure_interpretation="No salary disclosures available to evaluate.",
        compensation_range_interpretation="No verified pay range could be established.",
        skills_interpretation="Insufficient data to rank skills.",
        suggested_job_title="Niche Specialist",
        sourcing_strategy_note="Broaden geography or use direct outbound sourcing.",
    )
    brief = build_validated_market_brief(
        role="Niche Specialist",
        location="Small Town",
        stats=stats,
        draft=draft,
        questions_asked=[],
        answers_given={},
        postings_fetched_raw=0,
        postings_after_dedupe=0,
        total_api_calls=6,
        assumptions=["Zero postings after 2 retries."],
        api_errors=[],
    )
    assert brief.hiring_outlook == "Hard to fill"
    assert all(ins.confidence == "Low" for ins in brief.insights)
    assert brief.run_notes.search_retries_used == 2


def test_disclosed_salary_median_and_iqr_computed():
    from app.services.stats import compute_deterministic_stats

    postings = [
        {"id": "1", "title": "Backend Engineer", "company": "A", "salary_min": 80000, "salary_max": 100000, "salary_period": "annual", "salary_is_predicted": "0", "country_currency": "USD"},
        {"id": "2", "title": "Backend Engineer", "company": "B", "salary_min": 100000, "salary_max": 120000, "salary_period": "annual", "salary_is_predicted": "0", "country_currency": "USD"},
        {"id": "3", "title": "Backend Engineer", "company": "C", "salary_min": 120000, "salary_max": 140000, "salary_period": "annual", "salary_is_predicted": "0", "country_currency": "USD"},
        {"id": "4", "title": "Backend Engineer", "company": "D", "salary_min": 140000, "salary_max": 160000, "salary_period": "annual", "salary_is_predicted": "0", "country_currency": "USD"},
    ]
    skills = {"1": ["Python"], "2": ["Python"], "3": ["FastAPI"], "4": ["Docker"]}
    stats = compute_deterministic_stats(
        relevant_postings=postings,
        per_posting_skills=skills,
        target_currency="USD",
        retry_count=0,
        fx_rates={},
    )
    assert stats["employer_disclosed_salary_count"] == 4
    sal = stats["salary"]
    assert sal["median"] is not None and sal["median"] > 0
    assert sal["p25"] is not None and sal["p75"] is not None and sal["p75"] >= sal["p25"]
    assert sal["iqr_ratio"] is not None and sal["iqr_ratio"] > 0
