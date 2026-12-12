"""search_catalog: queries the seeded internal product catalog (SQLite)."""
from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select

from ... import db
from ...models import CatalogProduct
from ...schemas import CATEGORIES, SUPPORTED_CURRENCIES
from ..rules import CATEGORY_KEYWORD_EN
from .base import ToolContext, ToolError
from .fx import FxUnavailable

_GENERIC = {"laptop", "laptops", "smartphone", "smartphones", "phone", "phones", "tablet", "tablets",
            "headphones", "headphone", "monitor", "monitors", "smartwatch", "smartwatches", "camera",
            "cameras", "accessory", "accessories", "mobile", "wireless", "best", "good", "new"}


class SearchCatalogArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str = Field(..., min_length=1, max_length=80)
    category: str | None = None
    max_price: float | None = Field(None, ge=0)
    currency: str | None = None
    brand: str | None = Field(None, max_length=40)
    limit: int = Field(10, ge=1, le=20)

    @field_validator("category")
    @classmethod
    def _cat(cls, v: str | None) -> str | None:
        if v is not None and v not in CATEGORIES:
            raise ValueError(f"unknown category {v}")
        return v

    @field_validator("currency")
    @classmethod
    def _cur(cls, v: str | None) -> str | None:
        if v is not None and v.upper() not in SUPPORTED_CURRENCIES:
            raise ValueError(f"unsupported currency {v}")
        return v.upper() if v else v


def _tokens(text: str) -> set[str]:
    return {t for t in re.findall(r"[a-z0-9؀-ۿ]+", text.lower()) if len(t) > 1}


def catalog_row_to_raw(row: CatalogProduct, base_url: str) -> dict[str, Any]:
    return {
        "source": "catalog", "source_id": row.sku, "name": row.name, "name_ar": row.name_ar,
        "brand": row.brand, "category": row.category, "price": row.price, "currency": row.currency,
        "stock": row.stock, "rating": row.rating, "specs": dict(row.specs or {}),
        "url": f"{base_url.rstrip('/')}/api/catalog/{row.sku}",
        "last_updated": row.last_updated.isoformat() if row.last_updated else None,
    }


async def search_catalog(ctx: ToolContext, args: SearchCatalogArgs) -> dict[str, Any]:
    try:
        with db.SessionLocal() as session:
            stmt = select(CatalogProduct)
            if args.category:
                stmt = stmt.where(CatalogProduct.category == args.category)
            rows = list(session.scalars(stmt))
    except Exception as exc:  # database errors are reported, not raised to the agent loop
        raise ToolError(f"catalog database error: {type(exc).__name__}", retryable=True) from exc

    q_tokens = _tokens(args.query) - _GENERIC
    brand = args.brand.lower() if args.brand else None
    scored: list[tuple[float, CatalogProduct]] = []
    for row in rows:
        haystack = _tokens(" ".join([row.name, row.name_ar or "", row.brand or "", " ".join(row.tags or []),
                                     CATEGORY_KEYWORD_EN.get(row.category, "")]))
        if brand and (row.brand or "").lower() != brand:
            continue
        overlap = len(q_tokens & haystack) / len(q_tokens) if q_tokens else 0.0
        if q_tokens and overlap == 0 and not args.category:
            continue
        scored.append((overlap, row))

    filtered_out_price = 0
    unconverted = 0
    results: list[dict[str, Any]] = []
    for overlap, row in sorted(scored, key=lambda x: (-x[0], x[1].sku)):
        if args.max_price is not None and row.price is not None:
            cur = args.currency or ctx.target_currency
            try:
                price_cur, _, _ = await ctx.fx.convert(row.price, row.currency, cur)
            except FxUnavailable:
                unconverted += 1
                price_cur = None
            # lenient pre-filter (+15%); the ranking step applies the exact budget
            if price_cur is not None and price_cur > args.max_price * 1.15:
                filtered_out_price += 1
                continue
        raw = catalog_row_to_raw(row, ctx.settings.public_api_base_url)
        raw["match_score"] = round(overlap, 2)
        results.append(raw)
        if len(results) >= args.limit:
            break

    return {
        "count": len(results),
        "filtered_out_over_budget": filtered_out_price,
        "price_not_convertible": unconverted,
        "items": [{"key": f"catalog:{r['source_id']}", "name": r["name"], "price": r["price"],
                   "currency": r["currency"], "stock": r["stock"]} for r in results],
        "_raw_items": results,
    }
