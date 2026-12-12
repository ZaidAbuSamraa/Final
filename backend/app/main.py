"""FastAPI application: REST API for the product-research agent.

Interactive API docs: http://localhost:8000/docs (OpenAPI JSON at /openapi.json).
"""
from __future__ import annotations

import logging
import time
import uuid
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import db as dbm
from .agent.ranking import CRITERIA_DOC
from .agent.runner import ProductResearchAgent
from .agent.tools import build_registry
from .config import get_settings
from .llm import build_provider
from .models import CatalogProduct, Search
from .prompts import ALL_PROMPTS
from .schemas import CATEGORIES, SUPPORTED_CURRENCIES, SearchCreate, SearchResult
from .security import redact, require_api_key, search_rate_limit
from .seed import seed
from .services import export_csv, list_searches, load_search, metrics, persist_run, to_result

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("product_agent")


@asynccontextmanager
async def lifespan(app: FastAPI):
    dbm.init_db()
    with dbm.SessionLocal() as session:
        if not session.scalar(select(func.count()).select_from(CatalogProduct)):
            log.info("catalog empty - seeding %d products", seed())
    s = get_settings()
    provider = build_provider(s)
    log.info("startup env=%s llm_provider=%s model=%s configured=%s auth=%s",
             s.app_env, s.llm_provider, s.llm_model, provider.configured, bool(s.app_api_key))
    app.state.provider = provider
    yield


app = FastAPI(
    title="GRIDS Product Research Agent API",
    version="1.0.0",
    description="Agentic product search, comparison and evidence-backed recommendation (Arabic & English).",
    lifespan=lifespan,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in get_settings().cors_origins.split(",") if o.strip()],
    allow_methods=["GET", "POST", "DELETE"],
    allow_headers=["Content-Type", "X-API-Key"],
)


@app.middleware("http")
async def access_log(request: Request, call_next):
    request_id = uuid.uuid4().hex[:8]
    started = time.perf_counter()
    try:
        response = await call_next(request)
    except Exception:
        log.exception("rid=%s unhandled error on %s %s", request_id, request.method, request.url.path)
        return JSONResponse({"detail": "internal server error", "request_id": request_id}, status_code=500)
    response.headers["X-Request-ID"] = request_id
    log.info("rid=%s %s %s -> %s %dms", request_id, request.method, request.url.path, response.status_code,
             (time.perf_counter() - started) * 1000)
    return response


def get_db():
    yield from dbm.get_db()


def get_agent(request: Request) -> ProductResearchAgent:
    return ProductResearchAgent(get_settings(), request.app.state.provider, build_registry())


protected = [Depends(require_api_key)]


# --------------------------------------------------------------------------- #
@app.get("/api/health", tags=["meta"])
async def health(request: Request):
    """Liveness + configuration summary (no secrets)."""
    s = get_settings()
    provider = request.app.state.provider
    return {"status": "ok", "env": s.app_env,
            "llm": {"provider": provider.provider_name, "model": provider.model, "configured": provider.configured},
            "auth_required": bool(s.app_api_key)}


@app.get("/api/meta", tags=["meta"], dependencies=protected)
async def meta():
    """Tools, ranking criteria/weights, limits, prompts and supported values (shown in the dashboard)."""
    s = get_settings()
    return {
        "tools": build_registry().describe(),
        "ranking": {"weights": s.ranking_weights, "criteria": CRITERIA_DOC},
        "limits": {"agent_max_steps": s.agent_max_steps, "agent_max_replans": s.agent_max_replans,
                   "tool_timeout_s": s.tool_timeout_s, "tool_max_retries": s.tool_max_retries},
        "prompts": [{"name": p.name, "version": p.version, "hash": p.hash} for p in ALL_PROMPTS],
        "currencies": SUPPORTED_CURRENCIES, "categories": CATEGORIES,
        "fault_injection_enabled": s.fault_injection_enabled, "stale_after_days": s.stale_after_days,
    }


@app.post("/api/searches", response_model=SearchResult, status_code=201, tags=["searches"],
          dependencies=[*protected, Depends(search_rate_limit)])
async def create_search(payload: SearchCreate, agent: ProductResearchAgent = Depends(get_agent),
                        db: Session = Depends(get_db)):
    """Run the agent on a natural-language request and store everything it did."""
    run = await agent.run(payload)
    search = persist_run(db, run)
    log.info("search id=%s status=%s results=%d llm_calls=%d query=%r", search.id, run.status,
             len(run.products), len(run.recorder.records), redact(payload.query, 60))
    return to_result(load_search(db, search.id))


@app.get("/api/searches", tags=["searches"], dependencies=protected)
async def get_searches(
    db: Session = Depends(get_db), q: str | None = Query(None, max_length=100), status: str | None = None,
    language: Literal["ar", "en", "mixed"] | None = None, category: str | None = None,
    limit: int = Query(20, ge=1, le=100), offset: int = Query(0, ge=0),
):
    """Search history with filters."""
    total, items = list_searches(db, q=q, status=status, language=language, category=category,
                                 limit=limit, offset=offset)
    return {"total": total, "items": items}


@app.get("/api/searches/{search_id}", response_model=SearchResult, tags=["searches"], dependencies=protected)
async def get_search(search_id: str, db: Session = Depends(get_db)):
    search = load_search(db, search_id)
    if not search:
        raise HTTPException(404, "search not found")
    return to_result(search)


@app.delete("/api/searches/{search_id}", status_code=204, tags=["searches"], dependencies=protected)
async def delete_search(search_id: str, db: Session = Depends(get_db)):
    search = db.get(Search, search_id)
    if not search:
        raise HTTPException(404, "search not found")
    db.delete(search)
    db.commit()
    return Response(status_code=204)


@app.get("/api/searches/{search_id}/export", tags=["searches"], dependencies=protected)
async def export_search(search_id: str, format: Literal["json", "csv"] = "json", db: Session = Depends(get_db)):
    """Export a search (request, ranked products, recommendation, trace) as JSON or CSV."""
    search = load_search(db, search_id)
    if not search:
        raise HTTPException(404, "search not found")
    result = to_result(search)
    if format == "csv":
        return Response(export_csv(result), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="search-{search_id}.csv"'})
    return Response(result.model_dump_json(indent=2), media_type="application/json",
                    headers={"Content-Disposition": f'attachment; filename="search-{search_id}.json"'})


@app.get("/api/metrics", tags=["meta"], dependencies=protected)
async def get_metrics(db: Session = Depends(get_db)):
    """LLM usage (calls, tokens, estimated cost, latency) and search outcomes."""
    return metrics(db)


@app.get("/api/catalog/{sku}", tags=["catalog"])
async def get_catalog_product(sku: str, db: Session = Depends(get_db)):
    """Public, read-only source page for a catalog product (the `source_url` of catalog results)."""
    row = db.get(CatalogProduct, sku)
    if not row:
        raise HTTPException(404, "product not found")
    return {"sku": row.sku, "name": row.name, "name_ar": row.name_ar, "brand": row.brand, "category": row.category,
            "price": row.price, "currency": row.currency, "stock": row.stock, "rating": row.rating,
            "specs": row.specs, "last_updated": row.last_updated, "source": "GRIDS seeded catalog (synthetic data)"}
