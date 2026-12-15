"""Adzuna Jobs API client and LangChain @tool wrapper with query dedupe & budget guards."""

import asyncio
import contextvars
import json
import re
from dataclasses import dataclass, field
from typing import Any, Optional

import httpx
from langchain_core.tools import tool

from app.config import get_settings

# Official Adzuna country code -> local currency mapping
ADZUNA_COUNTRY_CURRENCY: dict[str, str] = {
    "us": "USD",
    "gb": "GBP",
    "in": "INR",
    "ca": "CAD",
    "au": "AUD",
    "de": "EUR",
    "fr": "EUR",
    "nl": "EUR",
    "at": "EUR",
    "it": "EUR",
    "es": "EUR",
    "be": "EUR",
    "ch": "CHF",
    "sg": "SGD",
    "nz": "NZD",
    "za": "ZAR",
    "br": "BRL",
    "pl": "PLN",
    "mx": "MXN",
}


def normalize_query_signature(
    country_code: str,
    what: str,
    where: str,
    max_days_old: int,
    page: int,
) -> str:
    """Create a canonical key to prevent identical repeat queries."""
    clean = lambda s: re.sub(r"\s+", " ", (s or "").strip().lower())
    return f"{clean(country_code)}|{clean(what)}|{clean(where)}|{int(max_days_old)}|{int(page)}"


@dataclass
class RunQueryTracker:
    """Per-run tracker preventing duplicate API queries and enforcing global API budget."""

    max_total_calls: int = 10
    executed_signatures: set[str] = field(default_factory=set)
    total_api_calls: int = 0

    def try_reserve(self, signature: str) -> tuple[bool, str]:
        if signature in self.executed_signatures:
            return False, "skipped_duplicate"
        if self.total_api_calls >= self.max_total_calls:
            return False, "global_budget_exhausted"
        self.executed_signatures.add(signature)
        self.total_api_calls += 1
        return True, "ok"


# ContextVar bound during fetch execution; safe for concurrent async runs
_active_query_tracker: contextvars.ContextVar[Optional[RunQueryTracker]] = contextvars.ContextVar(
    "active_query_tracker", default=None
)


def set_active_query_tracker(tracker: Optional[RunQueryTracker]) -> contextvars.Token:
    return _active_query_tracker.set(tracker)


def reset_active_query_tracker(token: contextvars.Token) -> None:
    _active_query_tracker.reset(token)


async def fetch_adzuna_raw(
    country_code: str,
    what: str,
    where: str = "",
    max_days_old: int = 30,
    page: int = 1,
    results_per_page: int = 50,
    client: Optional[httpx.AsyncClient] = None,
) -> dict[str, Any]:
    """Call Adzuna Jobs search endpoint with retries for transient failures/rate limits."""
    settings = get_settings()
    if not settings.adzuna_app_id or not settings.adzuna_app_key:
        return {
            "status": "error",
            "error": "Missing ADZUNA_APP_ID or ADZUNA_APP_KEY in environment.",
            "postings": [],
            "total_available": 0,
        }

    cc = (country_code or "us").strip().lower()
    if cc not in ADZUNA_COUNTRY_CURRENCY:
        cc = "us"

    url = f"{settings.adzuna_base_url}/{cc}/search/{max(1, int(page))}"
    params: dict[str, Any] = {
        "app_id": settings.adzuna_app_id,
        "app_key": settings.adzuna_app_key,
        "what": what.strip(),
        "results_per_page": min(max(1, int(results_per_page)), 50),
        "max_days_old": min(max(1, int(max_days_old)), 90),
        "content-type": "application/json",
    }
    if where and where.strip():
        params["where"] = where.strip()

    own_client = client is None
    if own_client:
        client = httpx.AsyncClient(timeout=settings.http_timeout_seconds)

    last_error = ""
    try:
        for attempt in range(3):
            try:
                resp = await client.get(url, params=params)
                if resp.status_code == 200:
                    payload = resp.json()
                    country_currency = ADZUNA_COUNTRY_CURRENCY[cc]
                    normalized = [
                        normalize_adzuna_posting(item, cc, country_currency)
                        for item in payload.get("results", [])
                    ]
                    return {
                        "status": "ok",
                        "country_code": cc,
                        "country_currency": country_currency,
                        "query": {"what": what, "where": where, "max_days_old": max_days_old, "page": page},
                        "total_available": int(payload.get("count", len(normalized))),
                        "returned_count": len(normalized),
                        "postings": normalized,
                    }
                raw_body = (resp.text or "").strip()
                is_html = raw_body.lower().startswith(("<!doctype", "<html")) or "<head>" in raw_body.lower()
                detail = (resp.reason_phrase or "Upstream error") if is_html else (raw_body[:160] or resp.reason_phrase or "Upstream error")
                err_msg = f"Adzuna HTTP {resp.status_code}: {detail}"

                if resp.status_code == 429 or resp.status_code >= 500:
                    last_error = err_msg
                    await asyncio.sleep(0.6 * (2**attempt))
                    continue
                return {
                    "status": "error",
                    "error": err_msg,
                    "postings": [],
                    "total_available": 0,
                }
            except (httpx.TimeoutException, httpx.RequestError) as exc:
                last_error = f"Adzuna request error: {exc}"
                await asyncio.sleep(0.5 * (2**attempt))
    finally:
        if own_client and client is not None:
            await client.aclose()

    return {
        "status": "error",
        "error": last_error or "Adzuna API failed after retries.",
        "postings": [],
        "total_available": 0,
    }


def normalize_adzuna_posting(raw: dict[str, Any], country_code: str, country_currency: str) -> dict[str, Any]:
    """Extract clean posting fields while preserving raw salary prediction & period metadata."""
    company_obj = raw.get("company") or {}
    location_obj = raw.get("location") or {}
    category_obj = raw.get("category") or {}

    return {
        "id": str(raw.get("id", "")),
        "title": (raw.get("title") or "").strip(),
        "company": (company_obj.get("display_name") or "Unknown").strip(),
        "location": (location_obj.get("display_name") or "").strip(),
        "location_area": location_obj.get("area") or [],
        "created": raw.get("created") or "",
        "description": (raw.get("description") or "").strip(),
        "redirect_url": raw.get("redirect_url") or "",
        "category": (category_obj.get("label") or "").strip(),
        "contract_time": raw.get("contract_time") or "",
        "contract_type": raw.get("contract_type") or "",
        "salary_min": raw.get("salary_min"),
        "salary_max": raw.get("salary_max"),
        "salary_is_predicted": str(raw.get("salary_is_predicted", "0")).strip(),
        "country_code": country_code,
        "country_currency": country_currency,
    }


@tool("search_jobs_adzuna")
async def search_jobs_adzuna(
    what: str,
    where: str = "",
    country_code: str = "us",
    max_days_old: int = 30,
    page: int = 1,
    results_per_page: int = 50,
) -> str:
    """Search real job postings via the Adzuna Jobs API.

    Args:
        what: Job title or keywords (e.g., "Data Analyst", "Software Engineer").
        where: City, state, or region (e.g., "Bangalore", "Austin, TX"). Leave empty for nationwide.
        country_code: Two-letter Adzuna country code (us, gb, in, ca, au, de, etc.).
        max_days_old: Maximum age of postings in days (7 to 90).
        page: 1-based pagination index.
        results_per_page: Number of postings to return per call (max 50).
    """
    sig = normalize_query_signature(country_code, what, where, max_days_old, page)
    tracker = _active_query_tracker.get()
    if tracker is not None:
        allowed, reason = tracker.try_reserve(sig)
        if not allowed:
            msg = (
                "Identical search query already executed in this run; try a different title variant, location, or page."
                if reason == "skipped_duplicate"
                else "Global API request cap reached for this run; proceed to analysis with collected postings."
            )
            return json.dumps(
                {
                    "status": reason,
                    "signature": sig,
                    "message": msg,
                    "postings": [],
                    "total_available": 0,
                }
            )

    result = await fetch_adzuna_raw(
        country_code=country_code,
        what=what,
        where=where,
        max_days_old=max_days_old,
        page=page,
        results_per_page=results_per_page,
    )
    result["signature"] = sig
    return json.dumps(result)