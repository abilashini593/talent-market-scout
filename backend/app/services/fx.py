"""Documented exchange-rate service using the ECB-backed Frankfurter API."""

from typing import Any, Optional
import httpx

from app.config import get_settings


async def get_fx_rate(
    from_currency: str,
    to_currency: str,
    client: Optional[httpx.AsyncClient] = None,
) -> Optional[dict[str, Any]]:
    """Fetch documented live FX rate from Frankfurter API; returns None if unavailable."""
    src = (from_currency or "").strip().upper()
    dst = (to_currency or "").strip().upper()
    if not src or not dst:
        return None
    if src == dst:
        return {
            "from_currency": src,
            "to_currency": dst,
            "rate": 1.0,
            "date": "identity",
            "source": "identity",
        }

    settings = get_settings()
    url = settings.frankfurter_base_url
    params = {"from": src, "to": dst}

    own_client = client is None
    if own_client:
        client = httpx.AsyncClient(timeout=settings.http_timeout_seconds)

    try:
        resp = await client.get(url, params=params)
        if resp.status_code != 200:
            return None
        data = resp.json()
        rate = data.get("rates", {}).get(dst)
        if rate is None:
            return None
        return {
            "from_currency": src,
            "to_currency": dst,
            "rate": float(rate),
            "date": data.get("date", "unknown"),
            "source": "Frankfurter API (European Central Bank reference rates)",
            "source_url": f"{url}?from={src}&to={dst}",
        }
    except (httpx.TimeoutException, httpx.RequestError, ValueError, TypeError):
        return None
    finally:
        if own_client and client is not None:
            await client.aclose()
