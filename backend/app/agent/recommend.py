"""Evidence-backed recommendation: LLM-written, then grounding-checked against the data.

If the model cites an unknown product, recommends an unpriced product while a budget exists,
or mentions a number that is not in the data, the LLM text is rejected and a deterministic
template recommendation is used instead (generated_by="template").
"""
from __future__ import annotations

import json
import re
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from ..llm import CallRecorder, LLMError, LLMProvider, call_structured
from ..prompts import RECOMMENDATION_PROMPT
from ..schemas import ProductRecord, Recommendation, RecommendationReason, SearchRequest
from .rules import normalize_digits

TOP_N = 5
_NUMBER = re.compile(r"(?<![\w.])(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)(?![\w.])")


class RecommendationOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    recommended_product_key: str | None
    alternative_product_keys: list[str] = Field(default_factory=list)
    summary: str = Field(..., min_length=3, max_length=800)  # too long -> repair round
    reasons: list[RecommendationReason] = Field(default_factory=list)
    caveats: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _fit_limits(self) -> "RecommendationOutput":
        # Strict JSON-schema modes do not enforce array lengths, and a real model returned four
        # alternatives. Trimming lists is harmless; text limits still go through the repair round.
        alts: list[str] = []
        for k in self.alternative_product_keys:
            if k != self.recommended_product_key and k not in alts:
                alts.append(k)
        self.alternative_product_keys = alts[:3]
        self.reasons = self.reasons[:6]
        self.caveats = self.caveats[:6]
        return self


def candidate_payload(products: list[ProductRecord]) -> list[dict[str, Any]]:
    out = []
    for p in products[:TOP_N]:
        out.append({
            "product_key": p.product_key, "rank": p.rank, "score": p.score, "name": p.name, "brand": p.brand,
            "price": p.price, "currency": p.currency, "price_converted": p.price_converted,
            "target_currency": p.target_currency, "availability": p.availability, "stock": p.stock,
            "rating": p.rating, "specs": p.specs, "spec_checks": p.spec_checks,
            "score_breakdown": p.score_breakdown, "is_stale": p.is_stale,
            "data_updated_at": p.data_updated_at.date().isoformat() if p.data_updated_at else None,
            "missing_fields": p.missing_fields,
            "conflicts": [c.model_dump() for c in p.conflicts],
            "sources": [s.source for s in p.sources],
        })
    return out


def _allowed_numbers(products: list[dict[str, Any]], req: SearchRequest) -> set[float]:
    nums: set[float] = set()

    def walk(v: Any) -> None:
        if isinstance(v, bool):
            return
        if isinstance(v, (int, float)):
            nums.add(round(float(v), 2))
        elif isinstance(v, str):
            for m in _NUMBER.finditer(normalize_digits(v)):
                nums.add(round(float(m.group(1).replace(",", "")), 2))
        elif isinstance(v, dict):
            for x in v.values():
                walk(x)
        elif isinstance(v, list):
            for x in v:
                walk(x)

    walk(products)
    walk(req.model_dump(exclude={"raw_query"}))
    walk(req.raw_query)
    return nums


def grounding_issues(rec: RecommendationOutput, products: list[dict[str, Any]], req: SearchRequest) -> list[str]:
    issues: list[str] = []
    keys = {p["product_key"] for p in products}
    by_key = {p["product_key"]: p for p in products}
    if rec.recommended_product_key is not None and rec.recommended_product_key not in keys:
        issues.append(f"recommended unknown product {rec.recommended_product_key!r}")
    for k in rec.alternative_product_keys:
        if k not in keys:
            issues.append(f"alternative is unknown product {k!r}")
    for r in rec.reasons:
        for k in r.evidence_product_keys:
            if k not in keys:
                issues.append(f"reason cites unknown product {k!r}")
    if rec.recommended_product_key in by_key:
        chosen = by_key[rec.recommended_product_key]
        if (req.budget_max is not None or req.budget_min is not None) and chosen["price_converted"] is None:
            issues.append("recommended a product whose price is unknown although a budget was given")
        if chosen.get("availability") == "out_of_stock" and any(
            p.get("availability") in ("in_stock", "low_stock") for p in products
        ):
            issues.append("recommended an out-of-stock product although an available product exists")
    allowed = _allowed_numbers(products, req)
    text = " ".join([rec.summary, *(r.text for r in rec.reasons), *rec.caveats])
    for m in _NUMBER.finditer(normalize_digits(text)):
        value = float(m.group(1).replace(",", ""))
        if value <= 10 and float(value).is_integer():
            continue  # ranks, counts, "top 3" ...
        if not any(abs(value - a) <= max(0.011, 0.005 * a) for a in allowed):
            issues.append(f"number {m.group(1)} does not appear in the product data")
    return issues


def _fmt_price(p: ProductRecord) -> str:
    if p.price_converted is not None:
        return f"{p.price_converted:,.2f} {p.target_currency}"
    if p.price is not None:
        return f"{p.price:,.2f} {p.currency}"
    return "—"


_AVAIL_AR = {"in_stock": "متوفر", "low_stock": "كمية محدودة", "out_of_stock": "غير متوفر", "unknown": "التوفر غير معروف"}
_AVAIL_EN = {"in_stock": "in stock", "low_stock": "low stock", "out_of_stock": "out of stock", "unknown": "availability unknown"}


def data_caveats(products: list[ProductRecord], ar: bool) -> list[str]:
    caveats = []
    for p in products[:TOP_N]:
        if "price" in p.missing_fields:
            caveats.append(f"سعر {p.name} غير متوفر من المصدر." if ar else f"{p.name}: price not provided by the source.")
        if p.is_stale and p.data_updated_at:
            d = p.data_updated_at.date().isoformat()
            caveats.append(f"بيانات {p.name} قديمة (آخر تحديث {d})." if ar else f"{p.name}: data is stale (last updated {d}).")
        for c in p.conflicts:
            caveats.append(
                f"تعارض في {c.field} بين المصادر لـ {p.name}." if ar else f"{p.name}: sources disagree on {c.field} ({c.resolution})."
            )
        unknown = [c["spec"] for c in p.spec_checks if c["status"] == "unknown"]
        if unknown:
            caveats.append(
                f"مواصفات غير معروفة لـ {p.name}: {', '.join(unknown)}." if ar
                else f"{p.name}: could not verify {', '.join(unknown)}."
            )
    return caveats[:6]


def template_recommendation(products: list[ProductRecord], excluded: list[ProductRecord], req: SearchRequest,
                            issues: list[str] | None = None) -> Recommendation:
    ar = req.language == "ar"
    if not products:
        closest = next((p for p in excluded if p.price_converted is not None), None)
        summary = ("لم يطابق أي منتج كل الشروط المطلوبة." if ar else "No product matched all of the requested constraints.")
        caveats = []
        if closest:
            caveats.append(
                f"أقرب خيار مستبعد: {closest.name} ({_fmt_price(closest)}) — {closest.exclusion_reason}." if ar
                else f"Closest excluded option: {closest.name} ({_fmt_price(closest)}) — {closest.exclusion_reason}."
            )
        caveats.append("جرّب رفع الميزانية أو تقليل المواصفات." if ar else "Try a higher budget or fewer required specs.")
        return Recommendation(recommended_product_key=None, summary=summary, caveats=caveats,
                              generated_by="template", grounding_passed=True, grounding_issues=issues or [])

    top = products[0]
    avail = (_AVAIL_AR if ar else _AVAIL_EN)[top.availability]
    if ar:
        summary = (f"التوصية: {top.name} بسعر {_fmt_price(top)} ({avail})، وهو الأعلى تقييماً حسب معايير الترتيب "
                   f"(النتيجة {top.score:.2f}).")
    else:
        summary = (f"Recommended: {top.name} at {_fmt_price(top)} ({avail}); it ranks first on the explicit "
                   f"ranking criteria (score {top.score:.2f}).")
    reasons = []
    met = [c["spec"] for c in top.spec_checks if c["status"] == "met"]
    if met:
        reasons.append(RecommendationReason(
            text=("يحقق المواصفات المطلوبة: " if ar else "Meets the requested specs: ") + ", ".join(met),
            evidence_product_keys=[top.product_key]))
    if req.budget_max is not None and top.price_converted is not None:
        reasons.append(RecommendationReason(
            text=(f"ضمن الميزانية ({_fmt_price(top)})." if ar else f"Within budget ({_fmt_price(top)})."),
            evidence_product_keys=[top.product_key]))
    if top.rating is not None:
        reasons.append(RecommendationReason(
            text=(f"تقييم {top.rating}/5." if ar else f"Rated {top.rating}/5."), evidence_product_keys=[top.product_key]))
    if len(products) > 1:
        alt = products[1]
        reasons.append(RecommendationReason(
            text=(f"البديل: {alt.name} بسعر {_fmt_price(alt)}." if ar else f"Alternative: {alt.name} at {_fmt_price(alt)}."),
            evidence_product_keys=[alt.product_key]))
    return Recommendation(
        recommended_product_key=top.product_key,
        alternative_product_keys=[p.product_key for p in products[1:3]],
        summary=summary, reasons=reasons, caveats=data_caveats(products, ar),
        generated_by="template", grounding_passed=True, grounding_issues=issues or [],
    )


async def recommend(
    provider: LLMProvider | None, products: list[ProductRecord], excluded: list[ProductRecord],
    req: SearchRequest, weights: dict[str, float], recorder: CallRecorder, *, llm_fail: bool = False,
) -> tuple[Recommendation, str | None]:
    """Returns (recommendation, error message if the LLM path failed)."""
    if not products or provider is None:
        return template_recommendation(products, excluded, req), None
    payload = candidate_payload(products)
    try:
        out = await call_structured(
            provider, RECOMMENDATION_PROMPT,
            {
                "query": req.raw_query,
                "request_json": req.model_dump_json(exclude={"raw_query"}),
                "weights_json": json.dumps(weights),
                "products_json": json.dumps(payload, ensure_ascii=False, default=str),
                "language_name": "Arabic" if req.language == "ar" else "English",
            },
            RecommendationOutput, purpose="recommendation", recorder=recorder, max_tokens=2048, fail=llm_fail,
        )
    except LLMError as exc:
        return template_recommendation(products, excluded, req), f"recommendation LLM call failed: {exc}"

    issues = grounding_issues(out, payload, req)
    if issues:
        return template_recommendation(products, excluded, req, issues), "LLM recommendation failed grounding checks"
    try:
        rec = Recommendation(**out.model_dump(), generated_by="llm", grounding_passed=True)
    except ValidationError as exc:  # never fail the whole search because of the model's output shape
        issue = f"LLM recommendation did not fit the schema: {exc.errors()[0]['msg']}"
        return template_recommendation(products, excluded, req, [issue]), issue
    # Data-derived caveats are always appended so missing/stale/conflicting info is never hidden.
    for c in data_caveats(products, req.language == "ar"):
        if c not in rec.caveats and len(rec.caveats) < 6:
            rec.caveats.append(c)
    return rec, None
