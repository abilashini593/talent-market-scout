"""Generate the two required sample runs using live Gemini and Adzuna API responses.

Never substitutes mock results if API credentials are missing.
"""

import asyncio
import json
import sys
import uuid
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
ROOT_DIR = BACKEND_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from langgraph.checkpoint.memory import MemorySaver
from langgraph.store.memory import InMemoryStore
from langgraph.types import Command

from app.config import get_settings
from app.graph.builder import build_scout_graph


async def run_sample_clear(graph) -> None:
    """Sample 1: Clear request ('Data Analyst, Bangalore') that skips Step 2 pause."""
    thread_id = str(uuid.uuid4())
    config = {"configurable": {"thread_id": thread_id, "user_id": "sample-runner"}}

    result = await graph.ainvoke(
        {
            "thread_id": thread_id,
            "user_id": "sample-runner",
            "role": "Data Analyst",
            "location": "Bangalore",
            "seniority": "Mid-level",
            "work_mode": "hybrid",
            "currency": "INR",
        },
        config=config,
    )

    if "__interrupt__" in result:
        raise RuntimeError(f"Expected clear request to skip pause, but got interrupt: {result['__interrupt__']}")

    out_dir = ROOT_DIR / "samples" / "clear_data_analyst_bangalore"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "brief.json").write_text(json.dumps(result["market_brief_json"], indent=2), encoding="utf-8")
    (out_dir / "brief.md").write_text(result["market_brief_markdown"], encoding="utf-8")
    (out_dir / "run_log.json").write_text(
        json.dumps(
            {
                "scenario": "clear_request",
                "input": {"role": "Data Analyst", "location": "Bangalore"},
                "paused_for_clarification": False,
                "questions_asked": [],
                "answers_given": {},
                "stats": result.get("deterministic_stats"),
                "search_history": result.get("search_history"),
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    print(f"[OK] Saved sample 1 to {out_dir}")


async def run_sample_ambiguous(graph) -> None:
    """Sample 2: Ambiguous request ('Engineer, Texas') that triggers Step 2 HITL pause."""
    thread_id = str(uuid.uuid4())
    config = {"configurable": {"thread_id": thread_id, "user_id": "sample-runner"}}

    paused = await graph.ainvoke(
        {
            "thread_id": thread_id,
            "user_id": "sample-runner",
            "role": "Engineer",
            "location": "Texas",
            "currency": "USD",
        },
        config=config,
    )

    if "__interrupt__" not in paused:
        raise RuntimeError("Expected ambiguous request ('Engineer, Texas') to trigger Step 2 interrupt().")

    interrupt_payload = paused["__interrupt__"][0].value
    questions = interrupt_payload.get("questions", [])
    answers = {}
    for q in questions:
        ql = q.lower()
        if any(k in ql for k in ("discipline", "type", "special", "field", "role", "kind")):
            answers[q] = "Backend Software Engineer (Python / Cloud)"
        elif any(k in ql for k in ("city", "metro", "state", "location", "where", "remote")):
            answers[q] = "Austin, TX (hybrid or on-site)"
        else:
            answers[q] = "Mid-to-Senior level, full-time permanent"

    resumed = await graph.ainvoke(Command(resume={"answers": answers}), config=config)

    out_dir = ROOT_DIR / "samples" / "ambiguous_engineer_texas"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "brief.json").write_text(json.dumps(resumed["market_brief_json"], indent=2), encoding="utf-8")
    (out_dir / "brief.md").write_text(resumed["market_brief_markdown"], encoding="utf-8")
    (out_dir / "run_log.json").write_text(
        json.dumps(
            {
                "scenario": "ambiguous_request",
                "input": {"role": "Engineer", "location": "Texas"},
                "paused_for_clarification": True,
                "questions_asked": questions,
                "answers_given": answers,
                "stats": resumed.get("deterministic_stats"),
                "search_history": resumed.get("search_history"),
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    print(f"[OK] Saved sample 2 to {out_dir}")


async def main() -> int:
    settings = get_settings()
    missing = []
    if not settings.gemini_api_key:
        missing.append("GEMINI_API_KEY")
    if not settings.adzuna_app_id:
        missing.append("ADZUNA_APP_ID")
    if not settings.adzuna_app_key:
        missing.append("ADZUNA_APP_KEY")

    if missing:
        print(
            f"[ABORTED] Cannot generate live sample runs because required credentials are missing: {', '.join(missing)}.\n"
            "Populate .env in the repository root with valid Gemini and Adzuna credentials and re-run this script. "
            "Mock results are never substituted for live sample runs."
        )
        return 1

    graph = build_scout_graph(checkpointer=MemorySaver(), store=InMemoryStore())
    await run_sample_clear(graph)
    await run_sample_ambiguous(graph)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
