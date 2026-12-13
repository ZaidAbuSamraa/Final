"""Currency conversion: live ECB reference rates (Frankfurter API) + official USD pegs."""
from __future__ import annotations

import asyncio
import time
from typing import Any

import httpx
from pydantic import BaseModel, ConfigDict, Field, field_validator

from ...schemas import SUPPORTED_CURRENCIES
from .base import ToolContext, ToolError

# Currencies fixed to the USD by their central banks (units per 1 USD).
USD_PEGS = {"JOD": 0.709, "SAR": 3.75, "AED": 3.6725, "QAR": 3.64}
LIVE_CURRENCIES = ("EUR", "GBP", "ILS", "TRY")
_CACHE_TTL_S = 3600


class FxUnavailable(ToolError):
    pass


class FxService:
    """Caches USD->X rates for an hour; one HTTP call covers every live currency."""

    _shared_cache: dict[str, Any] = {}
    # One in-flight fetch per event loop and endpoint: concurrent tools (search_catalog and
    # convert_currency run in parallel) wait for the same request instead of each sending one.
    _locks: dict[tuple[int, str], asyncio.Lock] = {}

    def __init__(self, http: httpx.AsyncClient, base_url: str, *, fail: bool = False):
        self.http = http
        self.base_url = base_url.rstrip("/")
        self.fail = fail

    def _cached(self) -> tuple[dict[str, float], str] | None:
        cached = self._shared_cache.get(self.base_url)
        if cached and time.time() - cached["fetched"] < _CACHE_TTL_S:
            return cached["rates"], cached["date"]
        return None

    async def _live_rates(self) -> tuple[dict[str, float], str]:
        if self.fail:
            raise FxUnavailable("exchange-rate API unavailable (simulated failure)", retryable=True)
        if (hit := self._cached()) is not None:
            return hit
        key = (id(asyncio.get_running_loop()), self.base_url)
        lock = self._locks.setdefault(key, asyncio.Lock())
        async with lock:
            if (hit := self._cached()) is not None:  # filled while we waited
                return hit
            return await self._fetch()

    async def _fetch(self) -> tuple[dict[str, float], str]:
        try:
            resp = await self.http.get(
                f"{self.base_url}/latest", params={"from": "USD", "to": ",".join(LIVE_CURRENCIES)},
                follow_redirects=True,
            )
        except httpx.HTTPError as exc:
            raise FxUnavailable(f"exchange-rate API unreachable: {type(exc).__name__}", retryable=True) from exc
        if resp.status_code != 200:
            raise FxUnavailable(f"exchange-rate API returned {resp.status_code}", retryable=resp.status_code >= 500)
        body = resp.json()
        rates = {k: float(v) for k, v in body.get("rates", {}).items()}
        self._shared_cache[self.base_url] = {"rates": rates, "date": body.get("date"), "fetched": time.time()}
        return rates, body.get("date", "")

    async def usd_to(self, currency: str) -> tuple[float, str]:
        if currency == "USD":
            return 1.0, "identity"
        if currency in USD_PEGS:
            return USD_PEGS[currency], "official USD peg"
        rates, date = await self._live_rates()
        if currency not in rates:
            raise FxUnavailable(f"no exchange rate for {currency}")
        return rates[currency], f"Frankfurter/ECB {date}"

    async def rate(self, from_currency: str, to_currency: str) -> tuple[float, str]:
        if from_currency == to_currency:
            return 1.0, "identity"
        r_from, s_from = await self.usd_to(from_currency)
        r_to, s_to = await self.usd_to(to_currency)
        sources = sorted({s for s in (s_from, s_to) if s != "identity"})
        return r_to / r_from, " + ".join(sources)

    async def convert(self, amount: float, from_currency: str, to_currency: str) -> tuple[float, float, str]:
        rate, source = await self.rate(from_currency, to_currency)
        return round(amount * rate, 2), rate, source


class ConvertCurrencyArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    amount: float = Field(..., ge=0, le=10_000_000)
    from_currency: str
    to_currency: str

    @field_validator("from_currency", "to_currency")
    @classmethod
    def _cur(cls, v: str) -> str:
        v = v.upper()
        if v not in SUPPORTED_CURRENCIES:
            raise ValueError(f"unsupported currency {v}")
        return v


async def convert_currency(ctx: ToolContext, args: ConvertCurrencyArgs) -> dict[str, Any]:
    converted, rate, source = await ctx.fx.convert(args.amount, args.from_currency, args.to_currency)
    return {
        "amount": args.amount, "from": args.from_currency, "to": args.to_currency,
        "converted": converted, "rate": round(rate, 6), "rate_source": source,
    }
