"""Persistence of agent runs + read models for the API (history, detail, export, metrics)."""
from __future__ import annotations

import csv
import io
import json
from typing import Any

from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session, selectinload

from .agent.runner import AgentRun
from .models import AgentStepRow, LLMCallRow, RecommendationRow, ResultProduct, Search, ToolResultRow
from .schemas import AgentStep, LLMUsage, ProductRecord, Recommendation, SearchRequest, SearchResult


def persist_run(db: Session, run: AgentRun) -> Search:
    req = run.request
    top = run.products[0] if run.products else None
    search = Search(
        raw_query=run.query, language=req.language if req else None, category=req.category if req else None,
        status=run.status, target_currency=run.target_currency,
        request_json=req.model_dump(mode="json") if req else None,
        comparison_json=run.comparison, warnings=run.warnings, sources_status=run.sources_status,
        llm_info=run.llm_info, result_count=len(run.products), top_product_name=top.name if top else None,
        duration_ms=run.duration_ms,
    )
    db.add(search)
    db.flush()
    for step in run.trace:
        db.add(AgentStepRow(search_id=search.id, step_no=step.step_no, kind=step.kind, name=step.name,
                            status=step.status, input_json=_jsonable(step.input), output_json=_jsonable(step.output),
                            error=step.error, attempts=step.attempts, duration_ms=step.duration_ms,
                            started_at=step.started_at))
    for tp in run.tool_payloads:
        db.add(ToolResultRow(search_id=search.id, step_no=tp["step_no"], tool=tp["tool"], ok=tp["ok"],
                             item_count=tp["item_count"], payload=_jsonable(tp["payload"])))
    position = 0
    for p in [*run.products, *run.excluded]:
        position += 1
        db.add(ResultProduct(search_id=search.id, position=position, product_key=p.product_key,
                             included=p.included, score=p.score, product_json=p.model_dump(mode="json")))
    if run.recommendation:
        db.add(RecommendationRow(search_id=search.id, generated_by=run.recommendation.generated_by,
                                 recommendation_json=run.recommendation.model_dump(mode="json")))
    for rec in run.recorder.records:
        db.add(LLMCallRow(search_id=search.id, **rec))
    db.commit()
    return search


def _jsonable(value: Any) -> Any:
    return json.loads(json.dumps(value, default=str, ensure_ascii=False))


def load_search(db: Session, search_id: str) -> Search | None:
    stmt = (
        select(Search).where(Search.id == search_id)
        .options(selectinload(Search.steps), selectinload(Search.products),
                 selectinload(Search.recommendation), selectinload(Search.llm_calls))
    )
    return db.scalars(stmt).first()


def to_result(search: Search) -> SearchResult:
    products = [ProductRecord.model_validate(p.product_json) for p in search.products]
    calls = search.llm_calls
    costs = [c.estimated_cost_usd for c in calls]
    usage = LLMUsage(
        calls=len(calls), input_tokens=sum(c.input_tokens for c in calls),
        output_tokens=sum(c.output_tokens for c in calls),
        estimated_cost_usd=None if any(c is None for c in costs) else round(sum(costs), 6),
        latency_ms=sum(c.latency_ms for c in calls),
    )
    return SearchResult(
        id=search.id, created_at=search.created_at, query=search.raw_query, status=search.status,  # type: ignore[arg-type]
        request=SearchRequest.model_validate(search.request_json) if search.request_json else None,
        target_currency=search.target_currency,
        products=[p for p in products if p.included], excluded_products=[p for p in products if not p.included],
        recommendation=Recommendation.model_validate(search.recommendation.recommendation_json)
        if search.recommendation else None,
        comparison=search.comparison_json, warnings=search.warnings or [], sources_status=search.sources_status or {},
        trace=[AgentStep(step_no=s.step_no, kind=s.kind, name=s.name, status=s.status, input=s.input_json,  # type: ignore[arg-type]
                         output=s.output_json, error=s.error, attempts=s.attempts, duration_ms=s.duration_ms,
                         started_at=s.started_at) for s in search.steps],
        llm={**(search.llm_info or {}), "calls": [
            {"purpose": c.purpose, "model": c.model, "prompt": f"{c.prompt_name}@{c.prompt_version}#{c.prompt_hash}",
             "ok": c.ok, "error": c.error, "latency_ms": c.latency_ms, "input_tokens": c.input_tokens,
             "output_tokens": c.output_tokens, "estimated_cost_usd": c.estimated_cost_usd} for c in calls]},
        usage=usage, duration_ms=search.duration_ms,
    )


def list_searches(db: Session, *, q: str | None, status: str | None, language: str | None, category: str | None,
                  limit: int, offset: int) -> tuple[int, list[dict[str, Any]]]:
    stmt = select(Search)
    if q:
        like = f"%{q}%"
        stmt = stmt.where(or_(Search.raw_query.ilike(like), Search.top_product_name.ilike(like)))
    if status:
        stmt = stmt.where(Search.status == status)
    if language:
        stmt = stmt.where(Search.language == language)
    if category:
        stmt = stmt.where(Search.category == category)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(stmt.order_by(Search.created_at.desc()).limit(limit).offset(offset)).all()
    return total, [{
        "id": r.id, "created_at": r.created_at, "query": r.raw_query, "status": r.status, "language": r.language,
        "category": r.category, "result_count": r.result_count, "top_product": r.top_product_name,
        "duration_ms": r.duration_ms, "warnings": len(r.warnings or []),
    } for r in rows]


def metrics(db: Session) -> dict[str, Any]:
    calls = db.execute(select(
        LLMCallRow.purpose, func.count(), func.sum(LLMCallRow.input_tokens), func.sum(LLMCallRow.output_tokens),
        func.sum(LLMCallRow.estimated_cost_usd), func.avg(LLMCallRow.latency_ms),
        func.sum(case((LLMCallRow.ok, 1), else_=0)),
    ).group_by(LLMCallRow.purpose)).all()
    statuses = dict(db.execute(select(Search.status, func.count()).group_by(Search.status)).all())
    return {
        "searches_by_status": statuses,
        "searches_total": sum(statuses.values()),
        "avg_search_duration_ms": round(db.scalar(select(func.avg(Search.duration_ms))) or 0),
        "llm_by_purpose": [{"purpose": p, "calls": c, "input_tokens": i or 0, "output_tokens": o or 0,
                            "estimated_cost_usd": round(cost or 0, 6), "avg_latency_ms": round(lat or 0),
                            "succeeded": int(ok or 0)} for p, c, i, o, cost, lat, ok in calls],
    }


CSV_COLUMNS = [
    "included", "rank", "score", "product_key", "name", "brand", "category", "price", "currency",
    "price_converted", "target_currency", "fx_source", "availability", "stock", "rating", "is_stale",
    "data_updated_at", "retrieved_at", "missing_fields", "conflicts", "exclusion_reason", "source_urls", "specs",
]


def export_csv(result: SearchResult) -> str:
    buf = io.StringIO()
    buf.write("﻿")  # BOM so Excel opens Arabic text correctly
    writer = csv.DictWriter(buf, fieldnames=CSV_COLUMNS)
    writer.writeheader()
    for p in [*result.products, *result.excluded_products]:
        writer.writerow({
            "included": p.included, "rank": p.rank, "score": p.score, "product_key": p.product_key,
            "name": p.name, "brand": p.brand, "category": p.category, "price": p.price, "currency": p.currency,
            "price_converted": p.price_converted, "target_currency": p.target_currency, "fx_source": p.fx_source,
            "availability": p.availability, "stock": p.stock, "rating": p.rating, "is_stale": p.is_stale,
            "data_updated_at": p.data_updated_at.isoformat() if p.data_updated_at else "",
            "retrieved_at": p.retrieved_at.isoformat(), "missing_fields": ";".join(p.missing_fields),
            "conflicts": ";".join(f"{c.field}: {c.resolution}" for c in p.conflicts),
            "exclusion_reason": p.exclusion_reason or "",
            "source_urls": " ".join(s.url for s in p.sources),
            "specs": json.dumps(p.specs, ensure_ascii=False),
        })
    return buf.getvalue()
