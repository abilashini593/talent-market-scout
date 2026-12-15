"""Pydantic models for LLM structured output, validation, and API contracts."""

from typing import Any, Literal, Optional
from pydantic import BaseModel, Field, model_validator


ConfidenceLevel = Literal["High", "Medium", "Low"]
HiringOutlook = Literal["Favourable", "Competitive", "Hard to fill"]
InsightCategory = Literal["demand", "compensation", "skills"]
PopulationLabel = Literal[
    "relevant postings",
    "employer-disclosed, period-verified postings",
]


class ClarityEvaluation(BaseModel):
    """Structured output for Step 2 ambiguity detection."""

    is_clear: bool = Field(
        description="True only if role specialization and specific hiring geography are unambiguous enough to search directly."
    )
    reason: str = Field(
        description="Brief explanation of why the request is clear or what is ambiguous."
    )
    clarifying_questions: list[str] = Field(
        default_factory=list,
        max_length=3,
        description="1 to 3 targeted clarifying questions if is_clear is False; empty list if True.",
    )
    inferred_country_code: str = Field(
        default="us",
        description="Two-letter Adzuna country code inferred from location (e.g., us, gb, in, ca, au, de).",
    )
    inferred_currency: str = Field(
        default="USD",
        description="Three-letter ISO currency code for the target market (e.g., USD, INR, GBP).",
    )

    @model_validator(mode="after")
    def validate_questions(self) -> "ClarityEvaluation":
        if not self.is_clear and len(self.clarifying_questions) == 0:
            self.clarifying_questions = [
                "Could you specify the exact role specialization or job titles you want to target?",
                "Should the search cover a specific city/metro area or the broader region, and is it remote, hybrid, or on-site?",
            ]
        if self.is_clear:
            self.clarifying_questions = []
        return self


class SearchPlanModel(BaseModel):
    """Structured output for Step 3 initial or broadened search plan."""

    title_variants: list[str] = Field(
        min_length=1,
        max_length=5,
        description="1 to 5 realistic job title variants to query.",
    )
    location_query: str = Field(
        min_length=1,
        description="Location string for the Adzuna 'where' parameter (empty string allowed only for nationwide/remote).",
    )
    country_code: str = Field(
        min_length=2,
        max_length=2,
        description="Two-letter Adzuna country code (us, gb, in, ca, au, de, fr, nl, sg, etc.).",
    )
    target_currency: str = Field(
        min_length=3,
        max_length=3,
        description="Target ISO currency code for compensation reporting.",
    )
    max_days_old: int = Field(
        default=30,
        ge=7,
        le=90,
        description="Posting recency window in days.",
    )
    target_postings: int = Field(
        default=50,
        ge=15,
        le=250,
        description="Target number of postings to collect.",
    )
    rationale: str = Field(
        default="",
        description="Short explanation of search query choices.",
    )


class PostingExtraction(BaseModel):
    """Per-posting semantic relevance and canonicalized skills."""

    posting_id: str = Field(description="Exact posting_id provided in the batch input.")
    is_relevant: bool = Field(
        description="True if this posting genuinely matches the target hiring role and seniority scope."
    )
    relevance_reason: str = Field(
        default="",
        description="Very brief reason if excluded or edge match.",
    )
    skills: list[str] = Field(
        default_factory=list,
        description=(
            "Distinct canonicalized technical/domain skills requested by this posting. "
            "Merge variants like 'Postgres'/'PostgreSQL' -> 'PostgreSQL', 'K8s' -> 'Kubernetes', "
            "'JS' -> 'JavaScript', 'Py' -> 'Python'."
        ),
    )


class BatchExtractionResult(BaseModel):
    """Structured output returned by each parallel batch analysis worker."""

    items: list[PostingExtraction] = Field(default_factory=list)


class Insight(BaseModel):
    """Evidence-backed market insight with strict population validation."""

    title: str = Field(min_length=2)
    category: InsightCategory
    finding: str = Field(
        min_length=10,
        description="Insight statement combining Python-verified evidence figures and qualitative interpretation.",
    )
    confidence: ConfidenceLevel
    sample_size: int = Field(ge=0)
    denominator: int = Field(ge=0)
    population_label: PopulationLabel
    evidence_summary: str = Field(
        min_length=5,
        description="Python-generated deterministic numerical evidence string.",
    )

    @model_validator(mode="after")
    def validate_population_and_confidence(self) -> "Insight":
        if self.denominator == 0 and self.sample_size != 0:
            raise ValueError("sample_size must be 0 when denominator is 0.")
        if self.denominator > 0 and self.sample_size > self.denominator:
            raise ValueError(
                f"sample_size ({self.sample_size}) cannot exceed denominator ({self.denominator})."
            )

        if self.category in ("demand", "skills"):
            if self.population_label != "relevant postings":
                raise ValueError(
                    f"Category '{self.category}' must use population_label='relevant postings'."
                )
        elif self.category == "compensation":
            if self.population_label == "employer-disclosed, period-verified postings":
                if self.sample_size != self.denominator:
                    raise ValueError(
                        "Salary range/percentile insights on disclosed postings must have sample_size == denominator."
                    )

        if self.denominator == 0 or self.sample_size == 0:
            if self.confidence != "Low":
                raise ValueError("Insights with zero supporting records must have Low confidence.")
        return self


class Recommendation(BaseModel):
    """Actionable recruiting guidance for the CSM and client."""

    suggested_job_title: str = Field(min_length=2)
    salary_band: str = Field(min_length=2)
    top_skills_to_lead: list[str] = Field(default_factory=list)
    sourcing_strategy_note: str = Field(default="")


class QualitativeBriefDraft(BaseModel):
    """Qualitative narrative sections produced by the LLM (all numbers supplied by Python)."""

    summary_narrative: str = Field(
        min_length=20,
        description="2-3 sentences summarizing the qualitative hiring market dynamics.",
    )
    demand_interpretation: str = Field(min_length=10)
    pay_disclosure_interpretation: str = Field(min_length=10)
    compensation_range_interpretation: str = Field(min_length=10)
    skills_interpretation: str = Field(min_length=10)
    suggested_job_title: str = Field(min_length=2)
    sourcing_strategy_note: str = Field(min_length=10)


class RunNotes(BaseModel):
    """Full auditability trail for the run."""

    seniority: Optional[str] = None
    work_mode: Optional[str] = None
    questions_asked: list[str] = Field(default_factory=list)
    answers_given: dict[str, str] = Field(default_factory=dict)
    postings_fetched_raw: int = Field(ge=0)
    postings_after_dedupe: int = Field(ge=0)
    postings_analysed_relevant: int = Field(ge=0)
    employer_disclosed_salary_count: int = Field(ge=0)
    predicted_salary_count: int = Field(ge=0)
    excluded_unverifiable_period_count: int = Field(ge=0)
    no_salary_count: int = Field(default=0, ge=0)
    search_retries_used: int = Field(ge=0, le=2)
    total_api_calls: int = Field(ge=0)
    assumptions: list[str] = Field(default_factory=list)
    fx_conversions: list[dict[str, Any]] = Field(default_factory=list)
    api_errors: list[str] = Field(default_factory=list)

class MarketBrief(BaseModel):
    """Complete structured Talent Market Brief (Step 5 output)."""

    role: str
    location: str
    summary: str
    insights: list[Insight] = Field(min_length=3)
    recommendations: Recommendation
    hiring_outlook: HiringOutlook
    hiring_outlook_reason: str
    run_notes: RunNotes


# --- FastAPI Request & Response Contracts ---

class RunCreateRequest(BaseModel):
    role: str = Field(..., min_length=1, examples=["Data Analyst"])
    location: str = Field(..., min_length=1, examples=["Bangalore"])
    seniority: Optional[str] = Field(default=None, examples=["Mid-level"])
    work_mode: Optional[str] = Field(default=None, examples=["hybrid"])
    currency: Optional[str] = Field(default=None, examples=["INR"])
    user_id: str = Field(default="default-csm")
    require_plan_approval: bool = Field(
        default=False,
        description="Optional second HITL pause allowing the user to review/edit the search plan before fetching.",
    )


class RunResumeRequest(BaseModel):
    answers: Optional[dict[str, str]] = None
    approved_plan: Optional[dict[str, Any]] = None
    currency: Optional[str] = None


class InterruptPayload(BaseModel):
    interrupt_type: Literal["clarify", "approve_plan"]
    questions: list[str] = Field(default_factory=list)
    reason: str = ""
    proposed_plan: Optional[dict[str, Any]] = None


class RunResponse(BaseModel):
    thread_id: str
    status: Literal["interrupted", "completed"]
    interrupt: Optional[InterruptPayload] = None
    brief_json: Optional[MarketBrief] = None
    brief_markdown: Optional[str] = None
    stats: Optional[dict[str, Any]] = None
    search_history: list[dict[str, Any]] = Field(default_factory=list)
