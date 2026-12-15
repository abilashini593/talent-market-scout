from app.services.stats import compute_hiring_outlook


def _base_stats(**overrides):
    stats = {
        "total_relevant_postings": 20,
        "employer_disclosed_salary_count": 6,
        "unique_employers": 12,
        "recent_7d_share": 0.20,
        "top_skill_concentration": 0.35,
        "disclosure_rate_pct": 30.0,
        "iqr_ratio": 0.25,
        "search_retries_used": 0,
    }
    stats.update(overrides)
    return stats


def test_outlook_favourable():
    outlook, reason = compute_hiring_outlook(
        _base_stats(
            total_relevant_postings=18,
            recent_7d_share=0.22,
            top_skill_concentration=0.40,
            iqr_ratio=0.20,
        )
    )
    assert outlook == "Favourable"
    assert "Steady hiring pace" in reason


def test_outlook_competitive():
    outlook, reason = compute_hiring_outlook(
        _base_stats(
            total_relevant_postings=68,
            employer_disclosed_salary_count=6,
            unique_employers=57,
            recent_7d_share=0.324,
            top_skill_concentration=0.426,
            disclosure_rate_pct=8.8,
            iqr_ratio=0.49,
        )
    )
    assert outlook == "Competitive"
    assert "57 employers actively hiring" in reason


def test_outlook_hard_to_fill_on_iqr_spread():
    outlook, reason = compute_hiring_outlook(
        _base_stats(
            total_relevant_postings=72,
            employer_disclosed_salary_count=8,
            unique_employers=55,
            recent_7d_share=0.264,
            top_skill_concentration=0.45,
            iqr_ratio=0.60,
        )
    )
    assert outlook == "Hard to fill"
    assert "Wide compensation spread" in reason


def test_outlook_hard_to_fill_on_thin_supply():
    outlook, reason = compute_hiring_outlook(
        _base_stats(
            total_relevant_postings=6,
            unique_employers=4,
            recent_7d_share=0.15,
            top_skill_concentration=0.30,
        )
    )
    assert outlook == "Hard to fill"
    assert "Thin active supply" in reason