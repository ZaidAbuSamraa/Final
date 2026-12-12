"""Explicit, explainable ranking. Hard constraints exclude; soft criteria score (weights in config)."""
from __future__ import annotations

import re
from typing import Any

from ..schemas import ProductRecord, SearchRequest, SpecRequirement
from .rules import _STOP_EN, GENERIC_PRODUCT_WORDS

AVAILABILITY_SCORE = {"in_stock": 1.0, "low_stock": 0.7, "unknown": 0.3, "out_of_stock": 0.0}

CRITERIA_DOC = {
    "budget_fit": "1.0 inside the budget range; below the minimum it falls linearly to 0 at half the minimum; "
                  "0 if the price is unknown",
    "spec_match": "share of requested specs that are verified as met (unknown spec = 0.25)",
    "relevance": "share of the specific model/brand words of the request found in the product name (1.0 if none)",
    "availability": "in stock 1.0, low stock 0.7, unknown 0.3, out of stock 0",
    "rating": "rating / 5 (unknown = 0.5)",
    "value": "cheapest matching product 1.0, most expensive 0 (min-max on converted price)",
    "freshness": "data updated within the stale window 1.0, stale 0.3",
}


def _num(value: Any) -> float | None:
    try:
        return float(str(value).strip().lower().replace("gb", "").replace("inch", ""))
    except (TypeError, ValueError):
        return None


def check_spec(product: ProductRecord, req: SpecRequirement) -> dict[str, Any]:
    actual = product.specs.get(req.name)
    result = {"spec": req.name, "operator": req.operator, "required": req.value, "actual": actual}
    if actual is None:
        return {**result, "status": "unknown"}
    if req.operator in (">=", "<="):
        a, r = _num(actual), _num(req.value)
        if a is None or r is None:
            return {**result, "status": "unknown"}
        ok = a >= r if req.operator == ">=" else a <= r
    elif req.operator == "contains":
        ok = req.value.strip().lower() in str(actual).lower()
    else:
        a, r = _num(actual), _num(req.value)
        ok = (a == r) if (a is not None and r is not None) else str(actual).strip().lower() == req.value.strip().lower()
    return {**result, "status": "met" if ok else "unmet"}


def specific_terms(req: SearchRequest) -> set[str]:
    terms: set[str] = set()
    for kw in req.keywords:
        terms |= set(re.findall(r"[a-z0-9]+", kw.lower()))
    return {t for t in terms if t not in GENERIC_PRODUCT_WORDS and t not in _STOP_EN and len(t) > 1}


def _relevance(p: ProductRecord, terms: set[str]) -> float:
    if not terms:
        return 1.0
    tokens = set(re.findall(r"[a-z0-9]+", f"{p.brand or ''} {p.name}".lower()))
    # Model identifiers (contain a digit: "s10", "14", "1000xm5") weigh half on their own, so a
    # request for a specific model prefers that model over a sibling from the same family.
    models = {t for t in terms if any(c.isdigit() for c in t)}
    words = terms - models
    word_score = sum(t in tokens for t in words) / len(words) if words else 1.0
    if not models:
        return word_score
    return 0.5 * word_score + 0.5 * sum(t in tokens for t in models) / len(models)


def _budget_fit(price: float | None, req: SearchRequest) -> float:
    if price is None:
        return 0.0
    # products over budget_max were already excluded
    if req.budget_min is not None and price < req.budget_min:
        return max(0.0, 1 - 2 * (req.budget_min - price) / req.budget_min)
    return 1.0


def _exclusion_reason(p: ProductRecord, req: SearchRequest, checks: list[dict[str, Any]]) -> str | None:
    if req.category and req.category != "other" and p.category and p.category != req.category:
        return f"different category ({p.category})"
    if req.brands and (not p.brand or p.brand.lower() not in {b.lower() for b in req.brands}):
        return f"brand not requested ({p.brand or 'unknown'})"
    if req.must_be_in_stock and p.availability == "out_of_stock":
        return "out of stock"
    if p.price_converted is not None:
        if req.budget_max is not None and p.price_converted > req.budget_max:
            return f"over budget ({p.price_converted:g} {p.target_currency} > {req.budget_max:g})"
        if req.budget_min is not None and p.price_converted < req.budget_min * 0.5:
            return f"far below the requested price range ({p.price_converted:g} {p.target_currency})"
    unmet = [c for c in checks if c["status"] == "unmet"]
    if unmet:
        c = unmet[0]
        return f"does not meet {c['spec']} {c['operator']} {c['required']} (has {c['actual']})"
    return None


def rank_products(
    products: list[ProductRecord], req: SearchRequest, weights: dict[str, float]
) -> tuple[list[ProductRecord], list[ProductRecord]]:
    included: list[ProductRecord] = []
    excluded: list[ProductRecord] = []
    for p in products:
        p = p.model_copy(deep=True)
        p.spec_checks = [check_spec(p, s) for s in req.specs]
        reason = _exclusion_reason(p, req, p.spec_checks)
        if reason:
            p.included, p.exclusion_reason = False, reason
            excluded.append(p)
        else:
            included.append(p)

    prices = [p.price_converted for p in included if p.price_converted is not None]
    lo, hi = (min(prices), max(prices)) if prices else (0.0, 0.0)
    terms = specific_terms(req)
    for p in included:
        known = p.price_converted is not None
        if req.specs:
            spec_match = sum(1.0 if c["status"] == "met" else 0.25 for c in p.spec_checks) / len(req.specs)
        else:
            spec_match = 1.0
        if known and hi > lo:
            value = 1 - (p.price_converted - lo) / (hi - lo)
        else:
            value = 1.0 if known else 0.0
        breakdown = {
            "budget_fit": _budget_fit(p.price_converted, req),
            "spec_match": spec_match,
            "relevance": _relevance(p, terms),
            "availability": AVAILABILITY_SCORE[p.availability],
            "rating": (p.rating / 5.0) if p.rating is not None else 0.5,
            "value": value,
            "freshness": 0.3 if p.is_stale else 1.0,
        }
        p.score_breakdown = {k: round(v, 3) for k, v in breakdown.items()}
        p.score = round(sum(weights[k] * breakdown[k] for k in weights), 4)

    included.sort(key=lambda p: (-(p.score or 0), p.price_converted if p.price_converted is not None else 1e12, p.name))
    for i, p in enumerate(included, start=1):
        p.rank = i
    excluded.sort(key=lambda p: (p.price_converted if p.price_converted is not None else 1e12))
    return included, excluded
