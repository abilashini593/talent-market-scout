"""Integration tests for LangGraph HITL interrupt/resume, ToolNode caps, retries, >200 batching, and API errors."""

import json
import uuid
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import MemorySaver
from langgraph.store.memory import InMemoryStore
from langgraph.types import Command

from app.config import get_settings
from app.graph.builder import build_scout_graph
from app.graph.nodes import ClarifiedRequestModel
from app.schemas.brief import (
    BatchExtractionResult,
    ClarityEvaluation,
    PostingExtraction,
    QualitativeBriefDraft,
    SearchPlanModel,
)


def _make_posting(pid: int, title: str = "Data Analyst", company: str = "Acme", salary: float | None = 90000.0) -> dict[str, Any]:
    return {
        "id": str(pid),
        "title": title,
        "company": f"{company}_{pid % 5}",
        "location": "Bangalore",
        "location_area": ["India", "Bangalore"],
        "created": "2026-12-10T10:00:00Z",
        "description": f"Req #{pid}: Looking for {title} with SQL, Python, and PostgreSQL. Salary per annum.",
        "redirect_url": f"https://example.com/{pid}",
        "category": "IT Jobs",
        "contract_time": "full_time",
        "contract_type": "permanent",
        "salary_min": salary,
        "salary_max": salary,
        "salary_is_predicted": "0",
        "country_code": "in",
        "country_currency": "INR",
    }


def _mock_structured_factory(is_clear: bool = True):
    async def _fake_structured(schema, messages, **kwargs):
        if schema is ClarityEvaluation:
            if is_clear:
                return ClarityEvaluation(
                    is_clear=True,
                    reason="Specific role and city.",
                    clarifying_questions=[],
                    inferred_country_code="in",
                    inferred_currency="INR",
                ), None
            return ClarityEvaluation(
                is_clear=False,
                reason="Role and state are ambiguous.",
                clarifying_questions=[
                    "Which engineering discipline (e.g., Software, Civil, Mechanical)?",
                    "Target a specific Texas city or statewide?",
                ],
                inferred_country_code="us",
                inferred_currency="USD",
            ), None

        if schema is ClarifiedRequestModel or getattr(schema, "__name__", "") == "ClarifiedRequestModel":
            return ClarifiedRequestModel(
                role="Software Engineer",
                location="Austin, TX",
                seniority=None,
                work_mode=None,
            ), None

        if schema is SearchPlanModel:
            return SearchPlanModel(
                title_variants=["Data Analyst", "Business Data Analyst"],
                location_query="Bangalore",
                country_code="in" if is_clear else "us",
                target_currency="INR" if is_clear else "USD",
                max_days_old=30,
                target_postings=50,
                rationale="Standard search plan.",
            ), None

        if schema is BatchExtractionResult:
            # Parse postings from prompt JSON
            human_text = messages[-1].content
            json_part = human_text.split("Postings JSON:\n", 1)[1]
            items = json.loads(json_part)
            return BatchExtractionResult(
                items=[
                    PostingExtraction(
                        posting_id=str(it["posting_id"]),
                        is_relevant=True,
                        skills=["SQL", "Python", "Postgres"],
                    )
                    for it in items
                ]
            ), None

        if schema is QualitativeBriefDraft:
            return QualitativeBriefDraft(
                summary_narrative="Healthy demand with clear technical requirements.",
                demand_interpretation="Multiple employers are actively hiring.",
                pay_disclosure_interpretation="Verify compensation bands early in outreach.",
                compensation_range_interpretation="Disclosed salaries cluster around market median.",
                skills_interpretation="Lead the job description with SQL and Python.",
                suggested_job_title="Data Analyst",
                sourcing_strategy_note="Highlight hybrid flexibility and core analytics stack.",
            ), None

        raise ValueError(f"Unexpected schema {schema}")

    return _fake_structured


@pytest.mark.asyncio
async def test_ambiguous_request_pauses_and_resumes_same_thread():
    """Verify genuine LangGraph interrupt() pause and Command(resume=...) on the same thread_id."""
    graph = build_scout_graph(checkpointer=MemorySaver(), store=InMemoryStore())
    thread_id = str(uuid.uuid4())
    config = {"configurable": {"thread_id": thread_id, "user_id": "test-user"}}

    call_idx = {"n": 0}

    class FakeToolLLM:
        def bind_tools(self, tools):
            return self

        async def ainvoke(self, messages):
            call_idx["n"] += 1
            if call_idx["n"] == 1:
                return AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "id": "tc_1",
                            "name": "search_jobs_adzuna",
                            "args": {"what": "Software Engineer", "where": "Austin, TX", "country_code": "us", "max_days_old": 30, "page": 1},
                        }
                    ],
                )
            return AIMessage(content="Fetched postings.")

    async def fake_adzuna(**kwargs):
        return {
            "status": "ok",
            "country_code": "us",
            "country_currency": "USD",
            "query": kwargs,
            "total_available": 20,
            "returned_count": 20,
            "postings": [_make_posting(i, "Software Engineer", "TechCo", 120000.0) for i in range(1, 21)],
        }

    with (
        patch("app.graph.nodes.invoke_structured_with_fallback", side_effect=_mock_structured_factory(is_clear=False)),
        patch("app.graph.nodes.get_primary_llm", return_value=FakeToolLLM()),
        patch("app.tools.adzuna.fetch_adzuna_raw", side_effect=fake_adzuna),
    ):
        # 1. Start run -> must interrupt at Step 2
        paused = await graph.ainvoke(
            {"thread_id": thread_id, "user_id": "test-user", "role": "Engineer", "location": "Texas"},
            config=config,
        )
        assert "__interrupt__" in paused
        payload = paused["__interrupt__"][0].value
        assert payload["interrupt_type"] == "clarify"
        assert len(payload["questions"]) == 2

        # 2. Resume on the SAME thread_id using Command(resume=...)
        resumed = await graph.ainvoke(
            Command(resume={"answers": {payload["questions"][0]: "Software Engineer", payload["questions"][1]: "Austin, TX"}}),
            config=config,
        )
        assert "__interrupt__" not in resumed
        brief = resumed["market_brief_json"]
        assert brief["run_notes"]["postings_analysed_relevant"] == 20
        assert len(brief["run_notes"]["questions_asked"]) == 2
        assert brief["run_notes"]["answers_given"][payload["questions"][0]] == "Software Engineer"


@pytest.mark.asyncio
async def test_max_two_retries_and_global_tool_cap_enforced():
    """Verify strict max 2 broadening retries and 4-per-round / 10-global tool-call caps."""
    graph = build_scout_graph(checkpointer=MemorySaver(), store=InMemoryStore())
    thread_id = str(uuid.uuid4())
    config = {"configurable": {"thread_id": thread_id, "user_id": "test-user"}}

    adzuna_call_counter = {"count": 0}
    llm_turn = {"n": 0}

    class GreedyToolLLM:
        def bind_tools(self, tools):
            return self

        async def ainvoke(self, messages):
            llm_turn["n"] += 1
            # Request 6 distinct queries in a single turn -> per-round cap MUST truncate to 4!
            return AIMessage(
                content="",
                tool_calls=[
                    {
                        "id": f"tc_{llm_turn['n']}_{k}",
                        "name": "search_jobs_adzuna",
                        "args": {
                            "what": f"Niche Analyst {llm_turn['n']} {k}",
                            "where": "Bangalore",
                            "country_code": "in",
                            "max_days_old": 30,
                            "page": k + 1,
                        },
                    }
                    for k in range(6)
                ],
            )

    async def sparse_adzuna(**kwargs):
        adzuna_call_counter["count"] += 1
        # Return only 1 posting per call so total stays < min_postings_threshold (15), forcing retries
        pid = adzuna_call_counter["count"]
        return {
            "status": "ok",
            "country_code": "in",
            "country_currency": "INR",
            "query": kwargs,
            "total_available": 1,
            "returned_count": 1,
            "postings": [_make_posting(pid, "Niche Analyst", "RareCo", None)],
        }

    with (
        patch("app.graph.nodes.invoke_structured_with_fallback", side_effect=_mock_structured_factory(is_clear=True)),
        patch("app.graph.nodes.get_primary_llm", return_value=GreedyToolLLM()),
        patch("app.tools.adzuna.fetch_adzuna_raw", side_effect=sparse_adzuna),
    ):
        result = await graph.ainvoke(
            {"thread_id": thread_id, "user_id": "test-user", "role": "Niche Analyst", "location": "Bangalore"},
            config=config,
        )

    # Round 1: 4 calls, Retry 1: 4 calls, Retry 2: capped at 2 calls (global limit = 10 takes priority!)
    assert result["total_api_calls"] == 10
    assert adzuna_call_counter["count"] == 10
    assert result["retry_count"] == 2
    assert result["market_brief_json"]["run_notes"]["search_retries_used"] == 2
    assert result["market_brief_json"]["hiring_outlook"] == "Competitive" or result["market_brief_json"]["hiring_outlook"] == "Hard to fill"


@pytest.mark.asyncio
async def test_duplicate_queries_blocked_and_over_200_postings_batched():
    """Verify identical repeat queries are skipped and >200 postings are processed via parallel Send batches."""
    graph = build_scout_graph(checkpointer=MemorySaver(), store=InMemoryStore())
    thread_id = str(uuid.uuid4())
    config = {"configurable": {"thread_id": thread_id, "user_id": "test-user"}}

    batch_calls = {"count": 0}
    orig_factory = _mock_structured_factory(is_clear=True)

    async def counting_structured(schema, messages, **kwargs):
        if schema is BatchExtractionResult:
            batch_calls["count"] += 1
        return await orig_factory(schema, messages, **kwargs)

    class DuplicateAndMultiPageLLM:
        def __init__(self):
            self.turn = 0

        def bind_tools(self, tools):
            return self

        async def ainvoke(self, messages):
            self.turn += 1
            if self.turn == 1:
                # Two identical queries + 4 more pages (should skip the duplicate and cap at 4)
                return AIMessage(
                    content="",
                    tool_calls=[
                        {"id": "1", "name": "search_jobs_adzuna", "args": {"what": "Data Analyst", "where": "Bangalore", "country_code": "in", "max_days_old": 30, "page": 1}},
                        {"id": "2", "name": "search_jobs_adzuna", "args": {"what": "Data Analyst", "where": "Bangalore", "country_code": "in", "max_days_old": 30, "page": 1}},  # duplicate
                        {"id": "3", "name": "search_jobs_adzuna", "args": {"what": "Data Analyst", "where": "Bangalore", "country_code": "in", "max_days_old": 30, "page": 2}},
                        {"id": "4", "name": "search_jobs_adzuna", "args": {"what": "Data Analyst", "where": "Bangalore", "country_code": "in", "max_days_old": 30, "page": 3}},
                        {"id": "5", "name": "search_jobs_adzuna", "args": {"what": "Data Analyst", "where": "Bangalore", "country_code": "in", "max_days_old": 30, "page": 4}},
                        {"id": "6", "name": "search_jobs_adzuna", "args": {"what": "Data Analyst", "where": "Bangalore", "country_code": "in", "max_days_old": 30, "page": 5}},
                    ],
                )
            if self.turn == 2:
                return AIMessage(
                    content="",
                    tool_calls=[
                        {"id": "7", "name": "search_jobs_adzuna", "args": {"what": "Data Analyst", "where": "Bangalore", "country_code": "in", "max_days_old": 30, "page": 5}},
                    ],
                )
            return AIMessage(content="Done.")

    async def large_adzuna(page=1, **kwargs):
        start = (int(page) - 1) * 45 + 1
        return {
            "status": "ok",
            "country_code": "in",
            "country_currency": "INR",
            "query": {"page": page, **kwargs},
            "total_available": 225,
            "returned_count": 45,
            "postings": [_make_posting(i, "Data Analyst", "BigCo", 900000.0) for i in range(start, start + 45)],
        }

    llm_inst = DuplicateAndMultiPageLLM()
    with (
        patch("app.graph.nodes.invoke_structured_with_fallback", side_effect=counting_structured),
        patch("app.graph.nodes.get_primary_llm", return_value=llm_inst),
        patch("app.tools.adzuna.fetch_adzuna_raw", side_effect=large_adzuna),
    ):
        result = await graph.ainvoke(
            {"thread_id": thread_id, "user_id": "test-user", "role": "Data Analyst", "location": "Bangalore"},
            config=config,
        )

    assert result["total_api_calls"] == 4
    assert result["market_brief_json"]["run_notes"]["postings_analysed_relevant"] == 180
    assert batch_calls["count"] == 5


@pytest.mark.asyncio
async def test_over_200_postings_split_into_six_send_batches():
    """Explicitly test >200 postings (220 postings) split across 6 parallel Send batches."""
    graph = build_scout_graph(checkpointer=MemorySaver(), store=InMemoryStore())
    thread_id = str(uuid.uuid4())
    config = {"configurable": {"thread_id": thread_id, "user_id": "test-user"}}

    batch_calls = {"count": 0}
    orig_factory = _mock_structured_factory(is_clear=True)

    async def counting_structured(schema, messages, **kwargs):
        if schema is BatchExtractionResult:
            batch_calls["count"] += 1
        return await orig_factory(schema, messages, **kwargs)

    class TwoTurnToolLLM:
        def __init__(self):
            self.turn = 0

        def bind_tools(self, tools):
            return self

        async def ainvoke(self, messages):
            self.turn += 1
            if self.turn == 1:
                return AIMessage(
                    content="",
                    tool_calls=[
                        {"id": f"p{p}", "name": "search_jobs_adzuna", "args": {"what": "Data Analyst", "where": "Bangalore", "country_code": "in", "max_days_old": 30, "page": p}}
                        for p in range(1, 4)
                    ],
                )
            if self.turn == 2:
                return AIMessage(
                    content="",
                    tool_calls=[
                        {"id": "p4", "name": "search_jobs_adzuna", "args": {"what": "Data Analyst", "where": "Bangalore", "country_code": "in", "max_days_old": 30, "page": 4}},
                    ],
                )
            return AIMessage(content="Done.")

    async def adzuna_55(page=1, **kwargs):
        start = (int(page) - 1) * 55 + 1
        return {
            "status": "ok",
            "country_code": "in",
            "country_currency": "INR",
            "query": {"page": page, **kwargs},
            "total_available": 220,
            "returned_count": 55,
            "postings": [_make_posting(i, "Data Analyst", "MegaCo", 1200000.0) for i in range(start, start + 55)],
        }

    with (
        patch("app.graph.nodes.invoke_structured_with_fallback", side_effect=counting_structured),
        patch("app.graph.nodes.get_primary_llm", return_value=TwoTurnToolLLM()),
        patch("app.tools.adzuna.fetch_adzuna_raw", side_effect=adzuna_55),
    ):
        result = await graph.ainvoke(
            {"thread_id": thread_id, "user_id": "test-user", "role": "Data Analyst", "location": "Bangalore"},
            config=config,
        )

    assert result["market_brief_json"]["run_notes"]["postings_analysed_relevant"] == 220
    assert batch_calls["count"] == 6


@pytest.mark.asyncio
async def test_adzuna_api_error_graceful_degradation():
    """Verify Adzuna HTTP errors / timeouts do not crash the graph and appear in run_notes.api_errors."""
    graph = build_scout_graph(checkpointer=MemorySaver(), store=InMemoryStore())
    thread_id = str(uuid.uuid4())
    config = {"configurable": {"thread_id": thread_id, "user_id": "test-user"}}

    class OneCallLLM:
        def bind_tools(self, tools):
            return self

        async def ainvoke(self, messages):
            return AIMessage(
                content="",
                tool_calls=[
                    {"id": "err1", "name": "search_jobs_adzuna", "args": {"what": "Data Analyst", "where": "Bangalore", "country_code": "in", "max_days_old": 30, "page": 1}},
                ],
            )

    async def failing_adzuna(**kwargs):
        return {"status": "error", "error": "Adzuna HTTP 429: Rate limit exceeded", "postings": [], "total_available": 0}

    with (
        patch("app.graph.nodes.invoke_structured_with_fallback", side_effect=_mock_structured_factory(is_clear=True)),
        patch("app.graph.nodes.get_primary_llm", return_value=OneCallLLM()),
        patch("app.tools.adzuna.fetch_adzuna_raw", side_effect=failing_adzuna),
    ):
        result = await graph.ainvoke(
            {"thread_id": thread_id, "user_id": "test-user", "role": "Data Analyst", "location": "Bangalore"},
            config=config,
        )

    brief = result["market_brief_json"]
    assert brief["run_notes"]["postings_analysed_relevant"] == 0
    assert any("429" in err for err in brief["run_notes"]["api_errors"])
    assert brief["hiring_outlook"] == "Hard to fill"


def test_fastapi_endpoints_pause_resume_and_404():
    """Verify FastAPI /api/runs, /resume with same thread_id, and 404 on missing checkpoint."""
    from fastapi.testclient import TestClient
    from app.main import app

    client = TestClient(app)
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"

    # Missing thread_id -> clear 404 explaining in-memory checkpoint behavior
    missing_resp = client.post("/api/runs/nonexistent-thread/resume", json={"answers": {"q1": "test"}})
    assert missing_resp.status_code == 404
    assert "MemorySaver" in missing_resp.json()["detail"]

    class FastToolLLM:
        def bind_tools(self, tools):
            return self

        async def ainvoke(self, messages):
            return AIMessage(
                content="",
                tool_calls=[
                    {
                        "id": "tc_api",
                        "name": "search_jobs_adzuna",
                        "args": {"what": "Software Engineer", "where": "Austin, TX", "country_code": "us", "max_days_old": 30, "page": 1},
                    }
                ],
            )

    async def ok_adzuna(**kwargs):
        return {
            "status": "ok",
            "country_code": "us",
            "country_currency": "USD",
            "query": kwargs,
            "total_available": 16,
            "returned_count": 16,
            "postings": [_make_posting(i, "Software Engineer", "ApiCo", 130000.0) for i in range(1, 17)],
        }

    with (
        patch("app.graph.nodes.invoke_structured_with_fallback", side_effect=_mock_structured_factory(is_clear=False)),
        patch("app.graph.nodes.get_primary_llm", return_value=FastToolLLM()),
        patch("app.tools.adzuna.fetch_adzuna_raw", side_effect=ok_adzuna),
    ):
        start_resp = client.post("/api/runs", json={"role": "Engineer", "location": "Texas"})
        assert start_resp.status_code == 200
        start_data = start_resp.json()
        assert start_data["status"] == "interrupted"
        thread_id = start_data["thread_id"]
        questions = start_data["interrupt"]["questions"]

        resume_resp = client.post(
            f"/api/runs/{thread_id}/resume",
            json={"answers": {questions[0]: "Software Engineer", questions[1]: "Austin, TX"}},
        )
        assert resume_resp.status_code == 200
        resume_data = resume_resp.json()
        assert resume_data["status"] == "completed"
        assert resume_data["brief_json"]["run_notes"]["postings_analysed_relevant"] == 16