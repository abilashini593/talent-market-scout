# Sample Runs (Live API Output)

Per project rules, sample runs (`clear_data_analyst_bangalore/` and `ambiguous_engineer_texas/`) are generated **strictly from live Gemini and Adzuna API responses**—never from mocked data.

## Status
Live sample runs have **not** yet been generated because `.env` API credentials (`GEMINI_API_KEY`, `ADZUNA_APP_ID`, `ADZUNA_APP_KEY`) are not currently configured in this environment.

## How to Generate
1. Copy `.env.example` to `.env` in the repository root and fill in your `GEMINI_API_KEY`, `ADZUNA_APP_ID`, and `ADZUNA_APP_KEY`.
2. Run:
   ```bash
   cd backend
   .venv\Scripts\python.exe scripts/generate_samples.py
   ```
   This executes both required scenarios (`Data Analyst, Bangalore` and `Engineer, Texas`) against live APIs and writes `brief.json`, `brief.md`, and `run_log.json` for each.
