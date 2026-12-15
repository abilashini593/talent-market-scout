"""Conditional edge routers for the Talent Market Scout StateGraph."""

from typing import Literal, Union
from langchain_core.messages import AIMessage
from langgraph.types import Send

from app.config import get_settings
from app.schemas.state import BatchAnalysisState, ScoutState


def route_after_clarity(state: ScoutState) -> Literal["clarify_pause", "plan_search"]:
    """Conditional edge #1: Pause for HITL clarification if request is ambiguous, else plan search."""
    if not state.get("is_clear", False):
        return "clarify_pause"
    return "plan_search"


def route_after_plan(state: ScoutState) -> Literal["approve_plan_pause", "init_fetch"]:
    """Optional second HITL pause for search plan approval/editing."""
    if state.get("require_plan_approval", False) and not state.get("plan_approved", False):
        return "approve_plan_pause"
    return "init_fetch"


def route_fetch_tools(state: ScoutState) -> Literal["fetch_tools", "collect_and_dedupe"]:
    """tools_condition-compatible router enforcing round (4) & global (10) API caps.

    Always routes to collect_and_dedupe when tool calling finishes or budget is exhausted,
    never directly to END.
    """
    settings = get_settings()
    messages = state.get("fetch_messages", [])
    if not messages:
        return "collect_and_dedupe"

    last_msg = messages[-1]
    round_calls = int(state.get("round_tool_calls", 0))
    total_calls = int(state.get("total_api_calls", 0))

    if total_calls >= settings.max_total_api_calls or round_calls >= settings.max_tool_calls_per_round:
        return "collect_and_dedupe"

    if isinstance(last_msg, AIMessage) and getattr(last_msg, "tool_calls", None):
        return "fetch_tools"

    return "collect_and_dedupe"


def route_after_collect(
    state: ScoutState,
) -> Union[Literal["broaden_search", "merge_and_stats"], list[Send]]:
    """Conditional edge #2: Broaden & retry (max 2) if too few postings, else dispatch Send batches."""
    settings = get_settings()
    deduped = state.get("deduped_postings", [])
    retry_count = int(state.get("retry_count", 0))
    total_calls = int(state.get("total_api_calls", 0))

    if (
        len(deduped) < settings.min_postings_threshold
        and retry_count < settings.max_search_retries
        and total_calls < settings.max_total_api_calls
    ):
        return "broaden_search"

    if not deduped:
        return "merge_and_stats"

    batch_size = max(1, settings.batch_size)
    batches = [deduped[i : i + batch_size] for i in range(0, len(deduped), batch_size)]

    return [
        Send(
            "analyse_batch",
            BatchAnalysisState(
                batch_index=idx,
                role=state.get("role", ""),
                location=state.get("location", ""),
                seniority=state.get("seniority"),
                work_mode=state.get("work_mode"),
                postings=batch,
            ),
        )
        for idx, batch in enumerate(batches)
    ]
