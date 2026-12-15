"""FastAPI server exposing the Talent Market Scout LangGraph agent."""

import json
import uuid
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from langgraph.checkpoint.memory import MemorySaver
from langgraph.store.memory import InMemoryStore
from langgraph.types import Command

from app.config import ROOT_DIR, get_settings
from app.graph.builder import build_scout_graph
from app.schemas.brief import (
    InterruptPayload,
    MarketBrief,
    RunCreateRequest,
    RunResponse,
    RunResumeRequest,
)

settings = get_settings()

app = FastAPI(
    title="Talent Market Scout Agent API",
    version="1.0.0",
    description="Human-in-the-loop LangGraph agent turning hiring requests into evidence-backed talent market briefs.",
)

allowed_origins = [
    origin.strip()
    for origin in settings.frontend_origin.split(",")
    if origin.strip()
] or ["*"]

app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins + ["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_origin_regex=r"https://.*\.vercel\.app",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

checkpointer = MemorySaver()
memory_store = InMemoryStore()
scout_graph = build_scout_graph(checkpointer=checkpointer, store=memory_store)


def _extract_interrupt_payload(graph_result: dict[str, Any], snapshot: Any) -> InterruptPayload | None:
    """Detect active LangGraph interrupt() payload from invoke output or state snapshot."""
    raw_interrupts = graph_result.get("__interrupt__") or []
    if not raw_interrupts and snapshot is not None:
        for task in getattr(snapshot, "tasks", []) or []:
            task_interrupts = getattr(task, "interrupts", []) or []
            if task_interrupts:
                raw_interrupts = task_interrupts
                break

    if not raw_interrupts:
        return None

    first = raw_interrupts[0]
    val = getattr(first, "value", first)
    if not isinstance(val, dict):
        return InterruptPayload(interrupt_type="clarify", questions=[str(val)], reason="Clarification required.")

    return InterruptPayload(
        interrupt_type=val.get("interrupt_type", "clarify"),
        questions=list(val.get("questions") or []),
        reason=str(val.get("reason") or ""),
        proposed_plan=val.get("proposed_plan"),
    )


def _build_run_response(thread_id: str, result: dict[str, Any], snapshot: Any) -> RunResponse:
    interrupt_info = _extract_interrupt_payload(result, snapshot)
    if interrupt_info is not None:
        return RunResponse(
            thread_id=thread_id,
            status="interrupted",
            interrupt=interrupt_info,
            search_history=list(result.get("search_history") or []),
        )

    brief_raw = result.get("market_brief_json")
    brief_obj = MarketBrief.model_validate(brief_raw) if brief_raw else None
    return RunResponse(
        thread_id=thread_id,
        status="completed",
        brief_json=brief_obj,
        brief_markdown=result.get("market_brief_markdown"),
        stats=result.get("deterministic_stats"),
        search_history=list(result.get("search_history") or []),
    )


@app.get("/health")
async def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "gemini_configured": bool(settings.gemini_api_key),
        "adzuna_configured": bool(settings.adzuna_app_id and settings.adzuna_app_key),
        "primary_model": settings.gemini_primary_model,
    }


@app.post("/api/runs", response_model=RunResponse)
async def create_run(req: RunCreateRequest) -> RunResponse:
    """Start a new Talent Market Scout graph execution on a fresh thread_id."""
    thread_id = str(uuid.uuid4())
    config = {"configurable": {"thread_id": thread_id, "user_id": req.user_id}}

    initial_state = {
        "thread_id": thread_id,
        "user_id": req.user_id,
        "role": req.role,
        "location": req.location,
        "seniority": req.seniority,
        "work_mode": req.work_mode,
        "currency": req.currency,
        "require_plan_approval": req.require_plan_approval,
    }

    try:
        result = await scout_graph.ainvoke(initial_state, config=config)
        snapshot = await scout_graph.aget_state(config)
        return _build_run_response(thread_id, result, snapshot)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Agent execution failed: {exc}") from exc


@app.post("/api/runs/{thread_id}/resume", response_model=RunResponse)
async def resume_run(thread_id: str, req: RunResumeRequest) -> RunResponse:
    """Resume a paused run on the exact same thread_id using Command(resume=...)."""
    config = {"configurable": {"thread_id": thread_id}}
    snapshot = await scout_graph.aget_state(config)
    if not snapshot or not snapshot.values:
        raise HTTPException(
            status_code=404,
            detail=(
                f"Thread '{thread_id}' not found in MemorySaver checkpoint store. "
                "In-memory checkpoints do not persist across backend restarts; please start a new run."
            ),
        )

    resume_payload: dict[str, Any] = {}
    if req.answers is not None:
        resume_payload["answers"] = req.answers
    if req.approved_plan is not None:
        resume_payload["approved_plan"] = req.approved_plan
    if req.currency is not None and req.currency.strip():
        resume_payload["currency"] = req.currency.strip().upper()

    try:
        result = await scout_graph.ainvoke(Command(resume=resume_payload), config=config)
        new_snapshot = await scout_graph.aget_state(config)
        return _build_run_response(thread_id, result, new_snapshot)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to resume run: {exc}") from exc


@app.get("/api/runs/{thread_id}", response_model=RunResponse)
async def get_run(thread_id: str) -> RunResponse:
    """Inspect checkpointed state for an existing thread_id."""
    config = {"configurable": {"thread_id": thread_id}}
    snapshot = await scout_graph.aget_state(config)
    if not snapshot or not snapshot.values:
        raise HTTPException(
            status_code=404,
            detail=f"Thread '{thread_id}' not found in MemorySaver checkpoint store.",
        )
    return _build_run_response(thread_id, snapshot.values, snapshot)


@app.get("/api/samples")
async def list_samples() -> list[dict[str, Any]]:
    """Return pre-generated sample runs from the samples/ directory if present."""
    samples_dir: Path = ROOT_DIR / "samples"
    if not samples_dir.exists():
        return []

    output: list[dict[str, Any]] = []
    for folder in sorted(samples_dir.iterdir()):
        if not folder.is_dir():
            continue
        brief_path = folder / "brief.json"
        md_path = folder / "brief.md"
        log_path = folder / "run_log.json"
        if brief_path.exists():
            try:
                brief_json = json.loads(brief_path.read_text(encoding="utf-8"))
                md_text = md_path.read_text(encoding="utf-8") if md_path.exists() else ""
                run_log = json.loads(log_path.read_text(encoding="utf-8")) if log_path.exists() else {}
                output.append(
                    {
                        "id": folder.name,
                        "brief_json": brief_json,
                        "brief_markdown": md_text,
                        "stats": run_log.get("stats"),
                        "run_log": run_log,
                    }
                )
            except Exception:
                continue
    return output

