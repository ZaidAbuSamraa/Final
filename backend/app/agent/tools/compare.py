"""compare_products: side-by-side price/spec comparison of already-retrieved products."""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from .base import ToolContext, ToolError

_HIGHER_IS_BETTER = {"ram_gb", "storage_gb", "refresh_hz", "battery_mah", "battery_hours", "camera_mp"}
_LOWER_IS_BETTER = {"weight_kg"}


class CompareProductsArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    product_keys: list[str] = Field(..., min_length=1, max_length=6)


def build_comparison(products: list[Any]) -> dict[str, Any]:
    spec_keys: list[str] = []
    for p in products:
        for k in p.specs:
            if k not in spec_keys:
                spec_keys.append(k)
    rows = []
    for p in products:
        rows.append({
            "product_key": p.product_key, "name": p.name, "brand": p.brand, "rank": p.rank,
            "price": p.price, "currency": p.currency, "price_converted": p.price_converted,
            "target_currency": p.target_currency, "availability": p.availability, "rating": p.rating,
            "sources": [{"source": s.source, "url": s.url} for s in p.sources],
            "specs": {k: p.specs.get(k) for k in spec_keys},
            "flags": (["stale"] if p.is_stale else []) + [f"missing:{m}" for m in p.missing_fields]
                     + [f"conflict:{c.field}" for c in p.conflicts],
        })
    highlights: dict[str, str] = {}
    priced = [r for r in rows if r["price_converted"] is not None]
    if priced:
        highlights["cheapest"] = min(priced, key=lambda r: r["price_converted"])["product_key"]
    rated = [r for r in rows if r["rating"] is not None]
    if rated:
        highlights["highest_rated"] = max(rated, key=lambda r: r["rating"])["product_key"]
    for k in spec_keys:
        vals = [(r["product_key"], r["specs"][k]) for r in rows if isinstance(r["specs"][k], (int, float))]
        if len(vals) >= 2 and (k in _HIGHER_IS_BETTER or k in _LOWER_IS_BETTER):
            pick = max if k in _HIGHER_IS_BETTER else min
            highlights[f"best_{k}"] = pick(vals, key=lambda kv: kv[1])[0]
    return {"spec_keys": spec_keys, "rows": rows, "highlights": highlights}


async def compare_products(ctx: ToolContext, args: CompareProductsArgs) -> dict[str, Any]:
    found = [ctx.products[k] for k in args.product_keys if k in ctx.products]
    unknown = [k for k in args.product_keys if k not in ctx.products]
    if not found:
        raise ToolError("none of the product keys have been retrieved yet", retryable=False)
    comparison = build_comparison(found)
    comparison["unknown_keys"] = unknown
    return comparison
