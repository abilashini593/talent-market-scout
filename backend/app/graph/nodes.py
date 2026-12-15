"""LangGraph node implementations for the Talent Market Scout Agent."""

import json
import re
from typing import Any, Optional

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langgraph.prebuilt import ToolNode
from langgraph.store.base import BaseStore
from langgraph.types import interrupt
from pydantic import BaseModel, Field

from app.config import get_settings
from app.schemas.brief import (
    BatchExtractionResult,
    ClarityEvaluation,
    QualitativeBriefDraft,
    SearchPlanModel,
)
from app.schemas.state import BatchAnalysisState, ScoutState
from app.services.fx import get_fx_rate
from app.services.llm import get_fallback_llm, get_primary_llm, invoke_structured_with_fallback
from app.services.markdown_export import render_brief_markdown
from app.services.stats import (
    build_validated_market_brief,
    compute_deterministic_stats,
    deduplicate_postings,
)
from app.tools.adzuna import (
    ADZUNA_COUNTRY_CURRENCY,
    RunQueryTracker,
    normalize_query_signature,
    reset_active_query_tracker,
    search_jobs_adzuna,
    set_active_query_tracker,
)

_adzuna_tool_node = ToolNode([search_jobs_adzuna], messages_key="fetch_messages")


class ClarifiedRequestModel(BaseModel):
    role: str = Field(
        description="Refined specific job role/title incorporating user answers, or original role if unchanged."
    )
    location: str = Field(
        description="Refined specific city/metro/region incorporating user answers, or original location if unchanged."
    )
    seniority: Optional[str] = Field(
        default=None,
        description="Refined seniority level (e.g., Junior, Mid-level, Senior, Lead), or null if unspecified.",
    )
    work_mode: Optional[str] = Field(
        default=None,
        description="Refined work mode (Remote, Hybrid, On-site), or null if unspecified.",
    )
    currency: Optional[str] = Field(
        default=None,
        description="Refined 3-letter ISO currency code (e.g., INR, USD, GBP, EUR) if explicitly requested in clarification answers, else null.",
    )


async def intake_node(state: ScoutState, store: Optional[BaseStore] = None) -> dict[str, Any]:
    """Step 1: Normalize incoming hiring request and load optional stored user preferences."""
    role = (state.get("role") or "").strip()
    location = (state.get("location") or "").strip()
    seniority = (state.get("seniority") or "").strip() or None
    work_mode = (state.get("work_mode") or "").strip() or None
    currency = (state.get("currency") or "").strip().upper() or None
    user_id = (state.get("user_id") or "default-csm").strip()

    assumptions = list(state.get("assumptions") or [])

    # Optional bonus: check LangGraph Store for persisted currency preference when no explicit currency is given
    if not currency and store is not None:
        try:
            item = await store.aget(("user_preferences", user_id), "preferences")
            if item and isinstance(item.value, dict) and item.value.get("currency"):
                pref_curr = str(item.value["currency"]).strip().upper()
                if pref_curr:
                    currency = pref_curr
                    assumptions.append(f"Loaded preferred currency '{currency}' from user preference store.")
        except Exception:
            pass

    raw_parts = [f"Role: {role}", f"Location: {location}"]
    if seniority:
        raw_parts.append(f"Seniority: {seniority}")
    if work_mode:
        raw_parts.append(f"Work mode: {work_mode}")
    if currency:
        raw_parts.append(f"Currency: {currency}")

    return {
        "role": role,
        "location": location,
        "seniority": seniority,
        "work_mode": work_mode,
        "currency": currency,
        "user_id": user_id,
        "raw_request": state.get("raw_request") or " | ".join(raw_parts),
        "assumptions": assumptions,
        "retry_count": 0,
        "round_tool_calls": 0,
        "total_api_calls": 0,
        "executed_queries": [],
        "search_history": [],
        "raw_postings": [],
        "deduped_postings": [],
        "fetch_errors": [],
        "clarification_answers": {},
        "clarifying_questions": [],
        "plan_approved": False,
    }


async def evaluate_clarity_node(state: ScoutState) -> dict[str, Any]:
    """Step 2 decision: Determine whether the hiring request needs clarification."""
    system_prompt = (
        "You are a senior recruiting market analyst at Joveo. Evaluate whether a client's hiring request "
        "is specific enough to search job postings accurately.\n"
        "Mark is_clear=False and generate 1-3 concise, targeted clarifying questions when:\n"
        "- The job role is overly broad or ambiguous across distinct disciplines (e.g., 'Engineer', 'Manager', 'Analyst' without specialization, unless obvious).\n"
        "- The location is an entire large state/province/country without specifying whether to search statewide or a specific city/metro (e.g., 'Texas', 'California', 'India').\n"
        "Mark is_clear=True ONLY when both the job specialization (e.g., 'Data Analyst', 'Backend Python Engineer') "
        "and a specific city/metro/targeted geography (e.g., 'Bangalore', 'Austin, TX', 'London') are clear.\n"
        "Also infer the 2-letter Adzuna country_code (us, gb, in, ca, au, de, fr, nl, sg, etc.) and 3-letter currency."
    )
    user_prompt = (
        f"Hiring request:\n"
        f"- Role: {state.get('role')}\n"
        f"- Location: {state.get('location')}\n"
        f"- Seniority: {state.get('seniority') or 'Not specified'}\n"
        f"- Work mode: {state.get('work_mode') or 'Not specified'}\n"
        f"- Preferred currency: {state.get('currency') or 'Not specified'}"
    )

    result, fallback_note = await invoke_structured_with_fallback(
        ClarityEvaluation,
        [SystemMessage(content=system_prompt), HumanMessage(content=user_prompt)],
    )
    assumptions = list(state.get("assumptions") or [])
    if fallback_note:
        assumptions.append(fallback_note)

    cc = result.inferred_country_code.lower()
    if cc not in ADZUNA_COUNTRY_CURRENCY:
        cc = "us"
    currency = state.get("currency") or result.inferred_currency.upper() or ADZUNA_COUNTRY_CURRENCY[cc]

    return {
        "is_clear": result.is_clear,
        "clarity_reason": result.reason,
        "clarifying_questions": result.clarifying_questions[:3],
        "currency": currency,
        "search_plan": {
            "country_code": cc,
            "target_currency": currency,
        },
        "assumptions": assumptions,
    }


async def clarify_pause_node(state: ScoutState) -> dict[str, Any]:
    """Step 2 HITL pause using LangGraph interrupt() and Command(resume=...)."""
    questions = state.get("clarifying_questions") or []
    resume_payload = interrupt(
        {
            "interrupt_type": "clarify",
            "questions": questions,
            "reason": state.get("clarity_reason", "Additional details are needed before searching."),
        }
    )

    answers: dict[str, str] = {}
    assumptions = list(state.get("assumptions") or [])

    if isinstance(resume_payload, dict):
        raw_answers = resume_payload.get("answers", resume_payload)
        if isinstance(raw_answers, dict):
            for idx, q in enumerate(questions):
                val = raw_answers.get(q) or raw_answers.get(f"q{idx + 1}") or raw_answers.get(str(idx)) or ""
                answers[q] = str(val).strip()
        else:
            answers[questions[0] if questions else "clarification"] = str(raw_answers).strip()
    elif isinstance(resume_payload, str):
        for idx, q in enumerate(questions):
            answers[q] = resume_payload.strip() if idx == 0 else ""

    resolved_role = (state.get("role") or "").strip()
    resolved_location = (state.get("location") or "").strip()
    resolved_seniority = (state.get("seniority") or "").strip() or None
    resolved_work_mode = (state.get("work_mode") or "").strip() or None
    resolved_currency = (state.get("currency") or "").strip().upper() or None

    vague_tokens = {"", "n/a", "na", "none", "any", "not sure", "don't know", "dont know", "skip", "whatever"}
    all_vague = all((ans.lower() in vague_tokens or len(ans) < 2) for ans in answers.values()) if answers else True
    if all_vague:
        assumptions.append(
            "User provided vague or empty clarification answers; proceeded with broad interpretation of role and location."
        )
    else:
        qa_text = "\n".join(f"Q: {q}\nA: {a or 'Not specified'}" for q, a in answers.items())
        system_prompt = (
            "Normalize a hiring request by merging the original request with the user's clarification answers.\n"
            "Ignore vague/empty answers ('not sure', 'any', blank) and preserve original values when an answer does not refine that field."
        )
        user_prompt = (
            f"Original Role: {resolved_role}\n"
            f"Original Location: {resolved_location}\n"
            f"Original Seniority: {resolved_seniority or 'Not specified'}\n"
            f"Original Work Mode: {resolved_work_mode or 'Not specified'}\n\n"
            f"Clarification Q&A:\n{qa_text}"
        )
        refined, fallback_note = await invoke_structured_with_fallback(
            ClarifiedRequestModel,
            [SystemMessage(content=system_prompt), HumanMessage(content=user_prompt)],
        )
        if fallback_note:
            assumptions.append(fallback_note)
        if refined.role and refined.role.strip():
            resolved_role = refined.role.strip()
        if refined.location and refined.location.strip():
            resolved_location = refined.location.strip()
        if refined.seniority and refined.seniority.strip().lower() not in vague_tokens:
            resolved_seniority = refined.seniority.strip()
        if refined.work_mode and refined.work_mode.strip().lower() not in vague_tokens:
            resolved_work_mode = refined.work_mode.strip()
        candidate_curr = (refined.currency or "").strip().upper()
        if not re.fullmatch(r"[A-Z]{3}", candidate_curr):
            joined_ans = " ".join(answers.values()).upper()
            match = re.search(r"\b(INR|USD|GBP|EUR|CAD|AUD|SGD|JPY|CHF|AED)\b", joined_ans)
            candidate_curr = match.group(1) if match else ""
        if re.fullmatch(r"[A-Z]{3}", candidate_curr) and candidate_curr != resolved_currency:
            prev_curr = resolved_currency or "unspecified"
            resolved_currency = candidate_curr
            assumptions.append(f"Overrode currency from '{prev_curr}' to '{resolved_currency}' based on clarification answers.")

    return {
        "role": resolved_role,
        "location": resolved_location,
        "seniority": resolved_seniority,
        "work_mode": resolved_work_mode,
        "currency": resolved_currency,
        "clarification_answers": answers,
        "assumptions": assumptions,
    }


async def plan_search_node(state: ScoutState) -> dict[str, Any]:
    """Step 3a: Draft initial search plan (title variants, location, date window, target postings)."""
    existing_plan = state.get("search_plan") or {}
    default_cc = existing_plan.get("country_code", "us")
    default_curr = state.get("currency") or existing_plan.get("target_currency") or ADZUNA_COUNTRY_CURRENCY.get(default_cc, "USD")

    qa_lines = [
        f"Q: {q}\nA: {a or 'Not specified'}"
        for q, a in (state.get("clarification_answers") or {}).items()
    ]
    qa_block = "\n".join(qa_lines) if qa_lines else "None (request was clear)."

    system_prompt = (
        "You are designing an Adzuna Jobs API search plan for a talent market scout.\n"
        "Produce 2-4 realistic job title variants, an appropriate Adzuna 'where' location query, "
        "the 2-letter country_code, target_currency, max_days_old (default 30), and target_postings (default 50).\n"
        "Incorporate all user clarification answers carefully."
    )
    user_prompt = (
        f"Role: {state.get('role')}\n"
        f"Location: {state.get('location')}\n"
        f"Seniority: {state.get('seniority') or 'Any'}\n"
        f"Work mode: {state.get('work_mode') or 'Any'}\n"
        f"Preferred currency: {default_curr}\n"
        f"Default country_code: {default_cc}\n"
        f"Clarifications:\n{qa_block}"
    )

    plan_model, fallback_note = await invoke_structured_with_fallback(
        SearchPlanModel,
        [SystemMessage(content=system_prompt), HumanMessage(content=user_prompt)],
    )
    assumptions = list(state.get("assumptions") or [])
    if fallback_note:
        assumptions.append(fallback_note)

    cc = plan_model.country_code.lower()
    if cc not in ADZUNA_COUNTRY_CURRENCY:
        cc = default_cc

    return {
        "search_plan": {
            "title_variants": plan_model.title_variants,
            "location_query": plan_model.location_query,
            "country_code": cc,
            "target_currency": state.get("currency") or ADZUNA_COUNTRY_CURRENCY[cc],
            "max_days_old": plan_model.max_days_old,
            "target_postings": plan_model.target_postings,
            "broadening_notes": [plan_model.rationale] if plan_model.rationale else [],
        },
        "assumptions": assumptions,
    }


async def approve_plan_pause_node(state: ScoutState) -> dict[str, Any]:
    """Optional second HITL pause allowing user to inspect or edit the search plan."""
    resume_payload = interrupt(
        {
            "interrupt_type": "approve_plan",
            "proposed_plan": state.get("search_plan", {}),
            "reason": "Review or adjust the proposed search title variants, location, or recency window before fetching.",
        }
    )

    updated_plan = dict(state.get("search_plan") or {})
    assumptions = list(state.get("assumptions") or [])
    if isinstance(resume_payload, dict):
        edited = resume_payload.get("approved_plan", resume_payload)
        if isinstance(edited, dict):
            if edited.get("title_variants"):
                updated_plan["title_variants"] = [str(t).strip() for t in edited["title_variants"] if str(t).strip()]
            if "location_query" in edited and edited["location_query"] is not None:
                updated_plan["location_query"] = str(edited["location_query"]).strip()
            if edited.get("max_days_old"):
                updated_plan["max_days_old"] = int(edited["max_days_old"])
            assumptions.append("Search plan reviewed/approved by user before fetching.")

    updated_curr = state.get("currency")
    if isinstance(resume_payload, dict) and isinstance(resume_payload.get("currency"), str):
        explicit_curr = resume_payload["currency"].strip().upper()
        if re.fullmatch(r"[A-Z]{3}", explicit_curr) and explicit_curr != updated_curr:
            prev_curr = updated_curr or "unspecified"
            updated_curr = explicit_curr
            updated_plan["target_currency"] = explicit_curr
            assumptions.append(f"Overrode currency from '{prev_curr}' to '{explicit_curr}' from updated request currency.")

    return {
        "search_plan": updated_plan,
        "currency": updated_curr,
        "plan_approved": True,
        "assumptions": assumptions,
    }


def _build_fetch_instruction(state: ScoutState, is_broaden: bool = False) -> list[Any]:
    plan = state.get("search_plan") or {}
    settings = get_settings()
    remaining_global = max(0, settings.max_total_api_calls - int(state.get("total_api_calls", 0)))
    round_budget = min(settings.max_tool_calls_per_round, remaining_global)

    executed = state.get("executed_queries") or []
    executed_str = "\n".join(f"- {sig}" for sig in executed) if executed else "None yet."

    sys_msg = SystemMessage(
        content=(
            "You are executing job market data collection using the `search_jobs_adzuna` tool.\n"
            "Rules:\n"
            f"1. You have at most {round_budget} tool calls in this round (global run cap: {settings.max_total_api_calls}).\n"
            "2. Issue 2-3 high-signal tool calls covering distinct title variants (or page 2 if page 1 has many results).\n"
            "3. NEVER repeat an already-executed query signature (country|what|where|max_days_old|page).\n"
            "4. Once you have sufficient results or exhausted unique queries for this round, stop calling tools and summarize briefly."
        )
    )

    prefix = (
        f"BROADENING RETRY #{state.get('retry_count', 1)}: Previous search returned only "
        f"{len(state.get('deduped_postings', []))} unique postings (below target {settings.min_postings_threshold}).\n"
        if is_broaden
        else "INITIAL FETCH ROUND:\n"
    )
    human_msg = HumanMessage(
        content=(
            f"{prefix}"
            f"Search plan:\n"
            f"- Title variants: {plan.get('title_variants', [state.get('role')])}\n"
            f"- Location query (where): {plan.get('location_query', state.get('location'))}\n"
            f"- Country code: {plan.get('country_code', 'us')}\n"
            f"- Max days old: {plan.get('max_days_old', 30)}\n"
            f"- Results per page: 50\n"
            f"Already executed queries (DO NOT REPEAT):\n{executed_str}"
        )
    )
    return [sys_msg, human_msg]


async def init_fetch_node(state: ScoutState) -> dict[str, Any]:
    """Initialize tool-calling messages for the first fetch round."""
    return {
        "round_tool_calls": 0,
        "fetch_messages": _build_fetch_instruction(state, is_broaden=False),
    }


async def fetch_agent_node(state: ScoutState) -> dict[str, Any]:
    """LLM tool-calling node: decides which search_jobs_adzuna calls to invoke."""
    settings = get_settings()
    round_calls = int(state.get("round_tool_calls", 0))
    total_calls = int(state.get("total_api_calls", 0))

    remaining_round = max(0, settings.max_tool_calls_per_round - round_calls)
    remaining_global = max(0, settings.max_total_api_calls - total_calls)
    allowed = min(remaining_round, remaining_global)

    if allowed <= 0:
        return {
            "fetch_messages": [
                AIMessage(
                    content=(
                        f"API call cap reached (round={round_calls}/{settings.max_tool_calls_per_round}, "
                        f"global={total_calls}/{settings.max_total_api_calls}). Moving to deduplication."
                    )
                )
            ]
        }

    messages = state.get("fetch_messages") or []
    try:
        llm = get_primary_llm(temperature=0.0).bind_tools([search_jobs_adzuna])
        ai_msg = await llm.ainvoke(messages)
    except Exception:
        llm_fb = get_fallback_llm(temperature=0.0).bind_tools([search_jobs_adzuna])
        ai_msg = await llm_fb.ainvoke(messages)

    raw_tool_calls = list(getattr(ai_msg, "tool_calls", None) or [])
    if not raw_tool_calls:
        return {"fetch_messages": [AIMessage(content=str(ai_msg.content or "Fetching complete."))]}

    executed_set = set(state.get("executed_queries") or [])
    seen_this_turn: set[str] = set()
    kept_calls: list[dict[str, Any]] = []

    plan = state.get("search_plan") or {}
    default_cc = plan.get("country_code", "us")

    for tc in raw_tool_calls:
        if len(kept_calls) >= allowed:
            break
        args = tc.get("args") or {}
        sig = normalize_query_signature(
            country_code=str(args.get("country_code") or default_cc),
            what=str(args.get("what") or ""),
            where=str(args.get("where") or ""),
            max_days_old=int(args.get("max_days_old") or 30),
            page=int(args.get("page") or 1),
        )
        if sig in executed_set or sig in seen_this_turn:
            continue
        seen_this_turn.add(sig)
        kept_calls.append(tc)

    if not kept_calls:
        return {
            "fetch_messages": [
                AIMessage(content="All candidate queries were already executed or capped; concluding fetch round.")
            ]
        }

    return {"fetch_messages": [AIMessage(content=str(ai_msg.content or ""), tool_calls=kept_calls)]}


async def fetch_tools_node(state: ScoutState) -> dict[str, Any]:
    """Execute tool calls via LangGraph ToolNode and track round/global caps & query signatures."""
    settings = get_settings()
    existing_sigs = list(state.get("executed_queries") or [])
    round_calls = int(state.get("round_tool_calls", 0))
    total_calls = int(state.get("total_api_calls", 0))

    tracker = RunQueryTracker(
        max_total_calls=settings.max_total_api_calls,
        executed_signatures=set(existing_sigs),
        total_api_calls=total_calls,
    )
    token = set_active_query_tracker(tracker)
    try:
        result = await _adzuna_tool_node.ainvoke(state)
    finally:
        reset_active_query_tracker(token)

    tool_messages = result.get("fetch_messages", [])
    executed_this_step = 0
    for msg in tool_messages:
        if isinstance(msg, ToolMessage):
            try:
                payload = json.loads(str(msg.content))
                if payload.get("status") in {"ok", "error"}:
                    executed_this_step += 1
            except json.JSONDecodeError:
                executed_this_step += 1

    return {
        "fetch_messages": tool_messages,
        "round_tool_calls": round_calls + executed_this_step,
        "total_api_calls": tracker.total_api_calls,
        "executed_queries": sorted(tracker.executed_signatures),
    }


async def collect_and_dedupe_node(state: ScoutState) -> dict[str, Any]:
    """Collect all postings returned by ToolNode calls and deduplicate deterministically."""
    raw_postings: list[dict[str, Any]] = []
    search_history: list[dict[str, Any]] = []
    fetch_errors: list[str] = []

    for msg in state.get("fetch_messages") or []:
        if isinstance(msg, ToolMessage):
            try:
                payload = json.loads(str(msg.content))
            except json.JSONDecodeError:
                continue

            status = payload.get("status")
            if status == "ok":
                postings = payload.get("postings") or []
                raw_postings.extend(postings)
                search_history.append(
                    {
                        "signature": payload.get("signature", ""),
                        "query": payload.get("query", {}),
                        "returned_count": len(postings),
                        "total_available": payload.get("total_available", len(postings)),
                        "status": "ok",
                    }
                )
            elif status == "error":
                err = payload.get("error", "Unknown Adzuna API error")
                fetch_errors.append(err)
                search_history.append(
                    {
                        "signature": payload.get("signature", ""),
                        "status": "error",
                        "error": err,
                    }
                )

    deduped = deduplicate_postings(raw_postings)
    return {
        "raw_postings": raw_postings,
        "deduped_postings": deduped,
        "search_history": search_history,
        "fetch_errors": fetch_errors,
    }


async def broaden_search_node(state: ScoutState) -> dict[str, Any]:
    """Step 3 retry: Broaden search scope (titles, geography, date window) up to max 2 retries."""
    retry_num = int(state.get("retry_count", 0)) + 1
    plan = dict(state.get("search_plan") or {})
    notes = list(plan.get("broadening_notes") or [])
    assumptions = list(state.get("assumptions") or [])

    role = state.get("role", "")
    old_days = int(plan.get("max_days_old", 30))
    new_days = 60 if retry_num == 1 else 90

    # Broaden title variants and location on retry 1 vs retry 2
    variants = list(plan.get("title_variants") or [role])
    loc_query = str(plan.get("location_query") or state.get("location") or "")

    if retry_num == 1:
        # Broaden title keywords & recency window
        base_words = [w for w in re.split(r"\s+", role.strip()) if w.lower() not in {"senior", "sr", "junior", "jr", "lead", "staff", "principal"}]
        broader_role = " ".join(base_words) if base_words else role
        if broader_role and broader_role not in variants:
            variants.append(broader_role)
        notes.append(f"Retry {retry_num}: Expanded recency to {new_days} days and broadened title variants.")
        assumptions.append(f"Search broadened (retry {retry_num}/2): expanded date range to {new_days} days and title variants.")
    else:
        # Retry 2: Drop city constraint to region/country level if needed
        if "," in loc_query:
            loc_query = loc_query.split(",")[-1].strip()
        elif loc_query:
            loc_query = ""
        notes.append(f"Retry {retry_num}: Widened geography ('{loc_query or 'nationwide'}') and recency to {new_days} days.")
        assumptions.append(
            f"Search broadened (retry {retry_num}/2): widened geography to '{loc_query or 'nationwide'}' and {new_days}-day window."
        )

    plan["title_variants"] = variants[:5]
    plan["location_query"] = loc_query
    plan["max_days_old"] = new_days
    plan["broadening_notes"] = notes

    updated_state_view: ScoutState = {
        **state,
        "retry_count": retry_num,
        "search_plan": plan,
    }
    return {
        "retry_count": retry_num,
        "round_tool_calls": 0,
        "search_plan": plan,
        "assumptions": assumptions,
        "fetch_messages": _build_fetch_instruction(updated_state_view, is_broaden=True),
    }


async def analyse_batch_node(state: BatchAnalysisState) -> dict[str, Any]:
    """Step 4 parallel worker (dispatched via Send): semantic relevance + canonical skills per posting."""
    postings = state["postings"]
    compact_items = [
        {
            "posting_id": str(p.get("id") or f"idx_{idx}"),
            "title": p.get("title", ""),
            "company": p.get("company", ""),
            "location": p.get("location", ""),
            "snippet": (p.get("description") or "")[:650],
        }
        for idx, p in enumerate(postings)
    ]

    sys_prompt = (
        "You are analysing a batch of job postings for semantic relevance and required skills.\n"
        "For EACH posting in the input:\n"
        "1. Set is_relevant=True if the posting genuinely aligns with the target role (reject clearly unrelated roles).\n"
        "2. Extract distinct technical, domain, and tool skills mentioned in that posting.\n"
        "3. Canonicalize skill spellings consistently (e.g., 'Postgres'->'PostgreSQL', 'K8s'->'Kubernetes', "
        "'JS'->'JavaScript', 'MS Excel'->'Excel', 'PowerBI'->'Power BI'). List each skill at most once per posting."
    )
    user_prompt = (
        f"Target Role: {state['role']}\n"
        f"Location: {state['location']}\n"
        f"Seniority: {state.get('seniority') or 'Any'}\n"
        f"Work Mode: {state.get('work_mode') or 'Any'}\n\n"
        f"Postings JSON:\n{json.dumps(compact_items)}"
    )

    try:
        result, note = await invoke_structured_with_fallback(
            BatchExtractionResult,
            [SystemMessage(content=sys_prompt), HumanMessage(content=user_prompt)],
        )
        return {
            "batch_analyses": [
                {
                    "batch_index": state["batch_index"],
                    "items": [item.model_dump() for item in result.items],
                    "note": note,
                }
            ]
        }
    except Exception as exc:
        # Graceful degradation: treat batch postings as relevant with no extracted skills rather than crashing
        fallback_items = [
            {
                "posting_id": item["posting_id"],
                "is_relevant": True,
                "relevance_reason": "Included via fallback after batch extraction error.",
                "skills": [],
            }
            for item in compact_items
        ]
        return {
            "batch_analyses": [
                {
                    "batch_index": state["batch_index"],
                    "items": fallback_items,
                    "note": f"Batch {state['batch_index']} extraction failed ({exc}); kept postings conservatively.",
                }
            ]
        }


async def merge_and_stats_node(state: ScoutState) -> dict[str, Any]:
    """Merge parallel batch extractions and compute deterministic Python statistics & outlook."""
    deduped = state.get("deduped_postings") or []
    batch_results = state.get("batch_analyses") or []
    assumptions = list(state.get("assumptions") or [])

    extraction_by_id: dict[str, dict[str, Any]] = {}
    for batch in batch_results:
        if batch.get("note"):
            assumptions.append(str(batch["note"]))
        for item in batch.get("items") or []:
            pid = str(item.get("posting_id") or "")
            if pid:
                extraction_by_id[pid] = item

    relevant_postings: list[dict[str, Any]] = []
    per_posting_skills: dict[str, list[str]] = {}

    for idx, p in enumerate(deduped):
        pid = str(p.get("id") or f"idx_{idx}")
        ext = extraction_by_id.get(pid)
        if ext is None or ext.get("is_relevant", True):
            relevant_postings.append(p)
            per_posting_skills[pid] = list(ext.get("skills", [])) if ext else []

    plan = state.get("search_plan") or {}
    target_currency = (
        state.get("currency")
        or plan.get("target_currency")
        or ADZUNA_COUNTRY_CURRENCY.get(plan.get("country_code", "us"), "USD")
    ).upper()

    # Documented FX conversion only when non-target currencies appear on non-predicted postings
    other_currencies = {
        str(p.get("country_currency") or "").upper()
        for p in relevant_postings
        if p.get("country_currency")
        and str(p.get("country_currency")).upper() != target_currency
        and (p.get("salary_min") is not None or p.get("salary_max") is not None)
        and str(p.get("salary_is_predicted", "0")).strip().lower() not in {"1", "true", "yes"}
    }

    fx_rates: dict[str, dict[str, Any]] = {}
    for src_curr in sorted(other_currencies):
        fx_info = await get_fx_rate(src_curr, target_currency)
        if fx_info:
            fx_rates[src_curr] = fx_info
        else:
            assumptions.append(
                f"Live FX rate unavailable for {src_curr}->{target_currency}; cross-currency salary records excluded."
            )

    stats = compute_deterministic_stats(
        relevant_postings=relevant_postings,
        per_posting_skills=per_posting_skills,
        target_currency=target_currency,
        retry_count=int(state.get("retry_count", 0)),
        fx_rates=fx_rates,
    )

    if int(state.get("retry_count", 0)) > 0 and len(relevant_postings) < get_settings().min_postings_threshold:
        assumptions.append(
            f"Proceeded with {len(relevant_postings)} relevant postings after exhausting "
            f"{state.get('retry_count')} broadening retries."
        )

    return {
        "relevant_postings": relevant_postings,
        "per_posting_skills": per_posting_skills,
        "deterministic_stats": stats,
        "fx_conversion_notes": stats.get("fx_conversions", []),
        "assumptions": assumptions,
    }


async def generate_brief_node(state: ScoutState, store: Optional[BaseStore] = None) -> dict[str, Any]:
    """Step 5: Generate qualitative brief draft, merge with validated Python stats, and render Markdown."""
    stats = state.get("deterministic_stats") or {}
    role = state.get("role", "")
    location = state.get("location", "")

    sys_prompt = (
        "You are a Joveo Customer Success analyst writing a concise, executive-ready qualitative interpretation "
        "around verified market statistics. Do NOT invent or alter any counts, percentages, or salary numbers—Python "
        "will prepend the verified quantitative evidence automatically. Focus on clear, actionable recruiting insights."
    )
    user_prompt = (
        f"Role: {role}\n"
        f"Location: {location}\n"
        f"Deterministic Market Stats:\n{json.dumps(stats, indent=2)}"
    )

    assumptions = list(state.get("assumptions") or [])
    try:
        draft, fallback_note = await invoke_structured_with_fallback(
            QualitativeBriefDraft,
            [SystemMessage(content=sys_prompt), HumanMessage(content=user_prompt)],
        )
        if fallback_note:
            assumptions.append(fallback_note)
    except Exception as exc:
        assumptions.append(f"Narrative generation fallback used due to LLM error: {exc}")
        top_sk = ", ".join(s["skill"] for s in stats.get("top_skills", [])[:3]) or "core domain skills"
        draft = QualitativeBriefDraft(
            summary_narrative=(
                f"Hiring activity reflects {stats.get('hiring_outlook', 'Competitive')} market conditions "
                f"with demand centered around {top_sk}."
            ),
            demand_interpretation="Posting volume and employer distribution indicate the current active hiring footprint.",
            pay_disclosure_interpretation="Low transparency can lengthen candidate screening if salary bands are omitted from ads.",
            compensation_range_interpretation="Verified disclosed ranges should be benchmarked against target seniority.",
            skills_interpretation=f"Prioritize {top_sk} prominently in job descriptions to attract qualified applicants.",
            suggested_job_title=role,
            sourcing_strategy_note="Lead job ads with verified pay bands and top technical requirements.",
        )

    brief = build_validated_market_brief(
        role=role,
        location=location,
        stats=stats,
        draft=draft,
        questions_asked=list(state.get("clarifying_questions") or []),
        answers_given=dict(state.get("clarification_answers") or {}),
        postings_fetched_raw=len(state.get("raw_postings") or []),
        postings_after_dedupe=len(state.get("deduped_postings") or []),
        total_api_calls=int(state.get("total_api_calls", 0)),
        assumptions=assumptions,
        api_errors=list(state.get("fetch_errors") or []),
        seniority=state.get("seniority"),
        work_mode=state.get("work_mode"),
    )
    markdown = render_brief_markdown(brief)

    # Optional bonus: persist user's currency preference across runs in InMemoryStore
    if store is not None and state.get("currency"):
        try:
            user_id = state.get("user_id", "default-csm")
            await store.aput(("user_preferences", user_id), "preferences", {"currency": state["currency"]})
        except Exception:
            pass

    return {
        "market_brief_json": brief.model_dump(),
        "market_brief_markdown": markdown,
        "assumptions": assumptions,
    }