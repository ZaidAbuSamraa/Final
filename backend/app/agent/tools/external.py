"""search_external_products: live public product API (DummyJSON, https://dummyjson.com/docs/products).

DummyJSON is a free, public, documented REST API that needs no key; its terms allow this use.
Prices are returned in USD. Responses are treated as untrusted data: text fields are truncated
and control characters are stripped before anything reaches the LLM.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from ...schemas import CATEGORIES
from .base import ToolContext, ToolError

# Our category -> DummyJSON category slugs (+ optional title filter for mixed categories)
CATEGORY_MAP: dict[str, tuple[list[str], str | None]] = {
    "laptops": (["laptops"], None),
    "smartphones": (["smartphones"], None),
    "tablets": (["tablets"], None),
    "headphones": (["mobile-accessories"], r"airpods|earphone|headphone|buds|headset"),
    "smartwatches": (["mobile-accessories"], r"watch"),
    "accessories": (["mobile-accessories"], r"charger|case|battery|power|cable|stand"),
}
_FIELDS = "id,title,description,category,price,rating,stock,brand,availabilityStatus,meta,tags"


class SearchExternalArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str = Field(..., min_length=1, max_length=80)
    category: str | None = None
    limit: int = Field(10, ge=1, le=20)

    @field_validator("category")
    @classmethod
    def _cat(cls, v: str | None) -> str | None:
        if v is not None and v not in CATEGORIES:
            raise ValueError(f"unknown category {v}")
        return v


def sanitize_text(text: str | None, limit: int = 240) -> str:
    if not text:
        return ""
    text = "".join(ch for ch in text if ch.isprintable())
    text = re.sub(r"\s+", " ", text)
    return text[:limit]


async def _get(ctx: ToolContext, path: str, params: dict[str, Any]) -> dict[str, Any]:
    url = ctx.settings.external_api_base_url.rstrip("/") + path
    resp = await ctx.http.get(url, params=params)
    if resp.status_code >= 500 or resp.status_code == 429:
        raise ToolError(f"external API returned {resp.status_code}", retryable=True)
    if resp.status_code >= 400:
        raise ToolError(f"external API rejected the request ({resp.status_code})", retryable=False)
    try:
        body = resp.json()
    except ValueError as exc:
        raise ToolError("external API returned invalid JSON", retryable=True) from exc
    if not isinstance(body, dict) or not isinstance(body.get("products"), list):
        raise ToolError("external API response has an unexpected shape", retryable=False)
    return body


async def search_external_products(ctx: ToolContext, args: SearchExternalArgs) -> dict[str, Any]:
    retrieved_at = datetime.now(timezone.utc).isoformat()
    products: dict[int, dict[str, Any]] = {}
    mapping = CATEGORY_MAP.get(args.category or "")

    query = args.query.strip()
    generic_query = mapping is not None and query.lower().rstrip("s") in {
        (args.category or "").rstrip("s"), "laptop", "smartphone", "phone", "tablet", "headphone", "smartwatch",
    }
    if not generic_query:
        body = await _get(ctx, "/products/search", {"q": query, "limit": 30, "select": _FIELDS})
        for p in body["products"]:
            products[p["id"]] = p
    if mapping:
        slugs, _ = mapping
        for slug in slugs:
            body = await _get(ctx, f"/products/category/{slug}", {"limit": 0, "select": _FIELDS})
            q_tokens = set(re.findall(r"[a-z0-9]+", query.lower())) - {"laptop", "laptops", "phone", "smartphone",
                                                                        "smartphones", "tablet", "tablets", "headphones",
                                                                        "wireless", "gaming", "smartwatch", "watch"}
            for p in body["products"]:
                hay = f"{p.get('title', '')} {p.get('brand', '')} {p.get('description', '')}".lower()
                if not q_tokens or any(t in hay for t in q_tokens) or generic_query:
                    products.setdefault(p["id"], p)

    items: list[dict[str, Any]] = []
    for p in products.values():
        if mapping:
            slugs, title_filter = mapping
            if p.get("category") not in slugs:
                continue
            if title_filter and not re.search(title_filter, p.get("title", ""), re.IGNORECASE):
                continue
        items.append({
            "source": "dummyjson",
            "source_id": str(p["id"]),
            "name": sanitize_text(p.get("title"), 120),
            "brand": sanitize_text(p.get("brand"), 40) or None,
            "category": args.category or p.get("category"),
            "external_category": p.get("category"),
            "description": sanitize_text(p.get("description")),
            "price": p.get("price"),
            "currency": "USD",
            "stock": p.get("stock"),
            "availability_status": p.get("availabilityStatus"),
            "rating": p.get("rating"),
            "url": f"https://dummyjson.com/products/{p['id']}",
            "listing_updated_at": (p.get("meta") or {}).get("updatedAt"),
            "retrieved_at": retrieved_at,
        })
        if len(items) >= args.limit:
            break
    return {
        "count": len(items),
        "items": [{"key": f"dummyjson:{i['source_id']}", "name": i["name"], "price": i["price"],
                   "currency": "USD", "availability": i["availability_status"]} for i in items],
        "_raw_items": items,
    }
