# Talent Market Scout Agent

A human-in-the-loop AI agent built with **LangGraph**, **LangChain (Gemini / Llama 3.3 70B)**, **FastAPI**, **React (Vite + Tailwind + Recharts)**, and the **Adzuna Jobs API**. It converts a hiring request into an evidence-backed talent market brief with traceable numbers, confidence tags, compensation benchmarks, and a deterministic hiring outlook.

## Architecture Overview

- **LangGraph `StateGraph` (`backend/app/graph/builder.py`)**:
  - **Typed State (`ScoutState` `TypedDict`)**: Tracks intake fields, Step 2 HITL clarifications, search plan, tool-call budgets, deduplicated postings, parallel batch extractions, deterministic statistics, and validated brief outputs.
  - **Checkpointing**: `MemorySaver` persists paused threads across `interrupt()` and `Command(resume=...)` using the same `thread_id`. *(Note: in-memory checkpoints reset if the backend restarts.)*
  - **Optional Long-Term Memory**: `InMemoryStore` remembers preferred currency per `user_id` across runs.
  - **Real `ToolNode` Loop**: `fetch_agent` (`ChatGoogleGenerativeAI` bound with `@tool search_jobs_adzuna`) routes to `ToolNode`, returns to `fetch_agent`, and routes to `collect_and_dedupe` once fetching completes or caps are reached (`4` calls/round, `10` total API requests per run, plus query deduplication).
  - **Retry Loop**: `route_after_collect` broadens queries (title variants, geography, date window) up to **2 retries** if unique postings fall below threshold.
  - **Parallel Batch Analysis (`Send` API)**: Splits large posting sets (`>200` supported cleanly) into `40`-posting batches processed in parallel via `Send("analyse_batch", ...)`.
- **Deterministic Python Verification (`backend/app/services/stats.py`)**:
  - **Predicted vs. Disclosed Pay**: Adzuna `salary_is_predicted` records are excluded from employer-disclosed compensation statistics. Disclosure rate is computed strictly as `employer_disclosed_verified / total_relevant_postings`.
  - **Explicit Period Verification**: No magnitude-based heuristics. Only postings with explicit period metadata or explicit textual cues (`per annum`, `per month`, `per hour`) are normalized; ambiguous records are excluded and logged in `Run notes`.
  - **Documented FX Conversion**: Cross-currency postings (when needed) use the ECB-backed **Frankfurter API** via `HTTPX`, logging the exact rate, date, and source.
  - **Strict Confidence Precedence** (`Low` → `Medium` → `High`):
    - Demand/Skills (`n = total_relevant_postings`): `Low` (`n < 10`), `Medium` (`10 <= n < 25` or `retry_count > 0`), `High` (`n >= 25` and `retry_count == 0`).
    - Compensation (`n_disclosed`): `Low` (`n_disclosed < 4` or `n < 10`), `Medium` (`4 <= n_disclosed < 10` or `10 <= n < 25` or `retry_count > 0`), `High` (`n_disclosed >= 10`, `n >= 25`, `retry_count == 0`).
  - **Deterministic Hiring Outlook**: Computed post-fetch from volume, 7-day posting velocity, employer count, skill concentration, disclosure rate, and `iqr_ratio` (`(P75 - P25) / median`, calculated only when `n_disclosed >= 4` and `median > 0`).

---

## Setup & Running Locally

### 1. Environment Variables
Copy `.env.example` to `.env` in the repository root and add your keys:
- `GEMINI_API_KEY` (Google AI Studio)
- `ADZUNA_APP_ID` and `ADZUNA_APP_KEY` (Adzuna Developer Portal)

### 2. Backend (FastAPI + Uvicorn)
```bash
cd backend
python -m venv .venv
# Windows: .venv\Scripts\activate  |  macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

### 3. Frontend (React + Vite + Tailwind)
```bash
cd frontend
npm install
npm run dev
```
Open `http://localhost:5173`.

### 4. Running Tests
```bash
cd backend
pytest -v
```

### 5. Generating Live Sample Runs (`samples/`)
With valid Gemini and Adzuna credentials in `.env`:
```bash
cd backend
python scripts/generate_samples.py
```

---

## Deployment

- **Backend (Render)**: Uses `render.yaml` (`rootDir: backend`, `uvicorn app.main:app --host 0.0.0.0 --port $PORT`). Configure `GEMINI_API_KEY`, `ADZUNA_APP_ID`, `ADZUNA_APP_KEY`, and `FRONTEND_ORIGIN` in Render env vars.
- **Frontend (Vercel)**: Deploy `frontend/` with Vite preset (`frontend/vercel.json` handles SPA routing) and set `VITE_API_BASE_URL` to your Render service URL.

## Known Limitations
- `MemorySaver` stores paused HITL threads in memory; restarting the backend clears unfinished runs.
- Compensation percentiles exclude postings where Adzuna omits explicit salary-period cues or marks salary as predicted, which can reduce sample size in markets with low pay transparency.
