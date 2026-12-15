"""TypedDict graph state definitions for LangGraph StateGraph."""

import operator
from typing import Annotated, Any, Optional, TypedDict

from langchain_core.messages import AnyMessage
from langgraph.graph.message import add_messages


class SearchPlanDict(TypedDict, total=False):
    """Structured search plan stored in graph state."""

    title_variants: list[str]
    location_query: str
    country_code: str
    target_currency: str
    max_days_old: int
    target_postings: int
    broadening_notes: list[str]


class ScoutState(TypedDict, total=False):
    """Explicit typed state schema for the Talent Market Scout StateGraph."""

    # --- Step 1: Intake ---
    thread_id: str
    user_id: str
    raw_request: str
    role: str
    location: str
    seniority: Optional[str]
    work_mode: Optional[str]
    currency: Optional[str]
    require_plan_approval: bool

    # --- Step 2: Human-in-the-Loop Clarification ---
    is_clear: bool
    clarity_reason: str
    clarifying_questions: list[str]
    clarification_answers: dict[str, str]
    assumptions: list[str]

    # --- Step 3: Search Planning, Tool Calling & Retry Control ---
    search_plan: SearchPlanDict
    plan_approved: bool
    fetch_messages: Annotated[list[AnyMessage], add_messages]
    round_tool_calls: int
    total_api_calls: int
    executed_queries: list[str]
    search_history: list[dict[str, Any]]
    raw_postings: list[dict[str, Any]]
    deduped_postings: list[dict[str, Any]]
    retry_count: int
    fetch_errors: list[str]

    # --- Step 4: Batched Analysis & Deterministic Stats ---
    batches: list[list[dict[str, Any]]]
    batch_analyses: Annotated[list[dict[str, Any]], operator.add]
    relevant_postings: list[dict[str, Any]]
    per_posting_skills: dict[str, list[str]]
    deterministic_stats: dict[str, Any]
    fx_conversion_notes: list[dict[str, Any]]

    # --- Step 5: Structured Output ---
    market_brief_json: dict[str, Any]
    market_brief_markdown: str


class BatchAnalysisState(TypedDict):
    """Payload dispatched to each parallel Send('analyse_batch_node', ...) worker."""

    batch_index: int
    role: str
    location: str
    seniority: Optional[str]
    work_mode: Optional[str]
    postings: list[dict[str, Any]]
