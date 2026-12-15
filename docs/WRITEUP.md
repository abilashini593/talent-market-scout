# Talent Market Scout Agent — Technical Write-Up

## 1. Architecture
The agent is modeled as an explicit LangGraph `StateGraph` (`backend/app/graph/builder.py`) backed by a typed `ScoutState` schema (`TypedDict`) and compiled with `MemorySaver` for thread-level checkpointing (plus an optional `InMemoryStore` for user currency preferences across runs).

```text
START -> intake -> evaluate_clarity
                     ├─ [ambiguous] -> clarify_pause (interrupt) -> plan_search
                     └─ [clear]     ------------------------------> plan_search
plan_search -> [optional approve_plan_pause (interrupt)] -> init_fetch
init_fetch -> fetch_agent <-> fetch_tools (ToolNode) -> collect_and_dedupe
collect_and_dedupe
  ├─ [deduped < threshold & retries < 2 & total_api_calls < 10] -> broaden_search -> fetch_agent
  └─ [else] -> Send("analyse_batch", ...) [parallel] -> merge_and_stats -> generate_brief -> END
```

**Why this structure:**
- **Explicit ToolNode loop (`fetch_agent` ↔ `fetch_tools` → `collect_and_dedupe`)**: Using `llm.bind_tools([search_jobs_adzuna])` alone only emits `tool_calls`. Routing through LangGraph's `ToolNode` executes real Adzuna `HTTPX` requests, returns `ToolMessage` observations, and enforces two independent budget caps—`4` calls per fetch round and `10` total API requests across the entire run (global limit takes priority)—alongside query-signature deduplication.
- **Strict LLM vs. Deterministic Python Separation**: Gemini (`gemini-2.5-flash` with gemini-2.5-flash-lite via `ChatGoogleGenerativeAI`) handles semantic tasks (ambiguity detection, query planning, per-posting relevance, skill canonicalization, and qualitative narrative). Python (`stats.py`) deterministically computes every figure: deduplicated counts, recency buckets, employer counts, per-posting skill frequencies, percentiles (`min`, `P25`, `median`, `P75`, `max`), `iqr_ratio` (only when `n_disclosed >= 4` and `median > 0`), confidence precedence (`Low` → `Medium` → `High`), and post-fetch `hiring_outlook` rules. Every `Insight` is validated by Pydantic (`sample_size`, `denominator`, `population_label`).

## 2. Human-in-the-Loop (HITL)
- **Step 2 Clarification Pause**: `evaluate_clarity` inspects role specialization and location granularity. Ambiguous requests (e.g., `"Engineer, Texas"`) route to `clarify_pause`, which calls LangGraph's `interrupt()` with 1–3 targeted questions. Execution suspends cleanly in `MemorySaver` under a `thread_id`.
- **Resuming Execution**: `POST /api/runs/{thread_id}/resume` resumes the exact same `thread_id` via `Command(resume=...)`. Answers feed directly into `plan_search`. Vague or blank user answers do not trigger infinite clarification loops—instead, the node logs explicit assumptions into `run_notes` and proceeds.
- **Optional Second Pause**: When `require_plan_approval=True`, `approve_plan_pause` lets the user inspect and edit title variants, location, or recency before fetching.
- **Checkpoint Persistence Note**: `MemorySaver` keeps checkpoints in process memory; a backend restart clears active paused threads (handled gracefully with HTTP `404`), which is acceptable for this single-instance assessment.

## 3. Failure Modes & Honest Limitations
- **Strict Salary-Period Verification**: Adzuna's API does not consistently populate a dedicated salary-period field for all postings. Rather than guessing periods from numeric magnitude, records lacking explicit metadata or explicit textual period cues (`per annum`, `per month`, `per hour`)—as well as `salary_is_predicted=1` estimates—are excluded from compensation percentiles. This preserves numerical integrity but can reduce `n_disclosed` in regions where employers omit period units.
- **Adzuna Keyword Search Noise**: Broadened title queries can return adjacent roles. Batched LLM relevance filtering removes obvious mismatches, though subtle seniority mismatches in brief snippets may still slip through.
- **Rate Limits & Model Malformed Output**: Both the Gemini API and Adzuna enforce rate limits on free tiers. `HTTPX` exponential backoff + configured fallback handling mitigate transient failures, while batch splitting (`BATCH_SIZE=40` via `Send`) keeps `>200`-posting runs within context and TPM limits.

## 4. What's Next
With more time, I would:
1. Replace `MemorySaver` with `PostgresSaver` (and persistent `PostgresStore`) so paused HITL threads survive server restarts and horizontal scaling.
2. Add full job-description fetching (or structured salary-extractor verification) to improve verified compensation coverage.
3. Introduce streaming SSE progress events from FastAPI to React so users watch each LangGraph node and `Send` batch complete in real time.
