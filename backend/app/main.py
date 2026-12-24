"""FastAPI application: briefs, the generation pipeline, review/versioning, visuals and export.

Interactive API docs: http://localhost:8002/docs (OpenAPI JSON at /openapi.json).
There is deliberately no endpoint that publishes to a social network.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi import Path as PathParam
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import ValidationError
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import db as dbm
from . import exports
from .audit import audit
from .config import get_settings
from .imaging import generate as imagegen
from .imaging.reference import ImageRejected, store_reference
from .llm import LLMError, build_providers
from .models import Asset, Brand, Campaign, ContentItem, new_id
from .pipeline import ActionError, Pipeline, interrupted
from .platforms import public_spec
from .prompts import prompt_versions
from .schemas import (CHECKLIST, OBJECTIVES, STAGES, TONES, AssetReview, BrandIn, CampaignCreate, CreativeRequest,
                      ItemApprove, ItemEdit, ItemRegenerate, ItemReject, ItemRestore, ReviewerOnly, VisualRequest)
from .security import model_rate_limit, redact, require_api_key
from .seed import DATA_DIR, seed
from .services import asset_view, brand_view, campaign_detail, campaign_summary, item_view, list_campaigns, metrics

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)  # its INFO lines contain full request URLs (image prompts)
log = logging.getLogger("marketing_engine")


@asynccontextmanager
async def lifespan(app: FastAPI):
    dbm.init_db()
    seeded = seed()
    s = get_settings()
    Path(s.media_dir).mkdir(parents=True, exist_ok=True)
    providers = build_providers(s)
    app.state.pipeline = Pipeline(s, providers)
    app.state.tasks = set()
    log.info("startup env=%s english=%s arabic=%s vision=%s configured=%s images=%s auth=%s seeded=%s", s.app_env,
             providers.english.model, providers.arabic.model, providers.vision.model, providers.english.configured,
             s.image_provider, bool(s.app_api_key), seeded)
    with dbm.SessionLocal() as session:  # crash recovery
        pending = interrupted(session)
        for asset in session.scalars(select(Asset).where(Asset.status == "generating")):
            asset.status, asset.error = "failed", "interrupted by a server restart"
        session.commit()
    for campaign_id in pending:
        spawn(app, app.state.pipeline.process(campaign_id))
    yield
    for task in list(app.state.tasks):
        task.cancel()


def spawn(app: FastAPI, coro) -> None:
    task = asyncio.create_task(coro)
    app.state.tasks.add(task)
    task.add_done_callback(app.state.tasks.discard)


app = FastAPI(
    title="GRIDS Creative Content & Marketing Engine API",
    version="1.0.0",
    description="Campaign brief → analysis → bilingual copy and 7-day plan → independent review → revision → visuals → "
                "human approval → export (Arabic & English). Nothing is published automatically.",
    lifespan=lifespan,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in get_settings().cors_origins.split(",") if o.strip()],
    allow_methods=["GET", "POST", "PATCH"],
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


@app.exception_handler(ActionError)
async def action_error(_: Request, exc: ActionError):
    return JSONResponse({"detail": str(exc)}, status_code=409)


@app.exception_handler(LLMError)
async def llm_error(_: Request, exc: LLMError):
    return JSONResponse({"detail": f"the model call failed: {exc}"}, status_code=502)


def get_db():
    yield from dbm.get_db()


def pipeline_of(request: Request) -> Pipeline:
    return request.app.state.pipeline


Db = Annotated[Session, Depends(get_db)]
Pipe = Annotated[Pipeline, Depends(pipeline_of)]
Id = Annotated[str, PathParam(pattern=r"^[a-f0-9]{16}$")]
api = APIRouter(prefix="/api", dependencies=[Depends(require_api_key)])
costly = [Depends(model_rate_limit)]


def found(row, what: str):
    if row is None:
        raise HTTPException(404, f"{what} not found")
    return row


# --------------------------------------------------------------------------- #
# Health, reference data
# --------------------------------------------------------------------------- #
@app.get("/api/health", tags=["system"])
def health(db: Db) -> dict[str, Any]:
    """Liveness for monitors: no key needed, no configuration details."""
    db.execute(text("select 1"))
    return {"status": "ok"}


@api.get("/meta", tags=["system"])
def meta(pipe: Pipe) -> dict[str, Any]:
    s, p = get_settings(), pipe.providers
    return {
        "models": {"english": p.english.model, "arabic": p.arabic.model, "vision": p.vision.model,
                   "provider": p.english.provider_name, "configured": p.english.configured,
                   "image": {"provider": s.image_provider, "model": imagegen.model_name(s), "configured": imagegen.configured(s)}},
        "prompts": prompt_versions(), "platforms": public_spec(), "checklist": CHECKLIST, "stages": STAGES, "tones": TONES,
        "objectives": OBJECTIVES, "fault_injection": s.fault_injection_enabled,
        "limits": {"upload_mb": s.max_upload_mb, "reference_images": s.max_reference_images},
        "publishing": "disabled: the system only exports files",
    }


@api.get("/templates", tags=["system"])
def templates() -> Any:
    """Reusable campaign templates: defaults for objective, tone, platforms and constraints."""
    return json.loads((DATA_DIR / "templates.json").read_text(encoding="utf-8"))


@api.get("/samples", tags=["system"])
def samples() -> Any:
    """Two complete sample briefs for the synthetic brands."""
    return json.loads((DATA_DIR / "sample_briefs.json").read_text(encoding="utf-8"))


@api.get("/metrics", tags=["system"])
def get_metrics(db: Db) -> dict[str, Any]:
    return metrics(db)


# --------------------------------------------------------------------------- #
# Brand knowledge base
# --------------------------------------------------------------------------- #
@api.get("/brands", tags=["brands"])
def brands(db: Db) -> list[dict[str, Any]]:
    return [brand_view(b) for b in db.scalars(select(Brand).order_by(Brand.name))]


@api.post("/brands", tags=["brands"], status_code=201)
def create_brand(body: BrandIn, db: Db) -> dict[str, Any]:
    brand = Brand(**body.model_dump())
    db.add(brand)
    try:
        db.flush()
    except IntegrityError as exc:
        raise HTTPException(409, "a brand with this name already exists") from exc
    audit(db, "dashboard", "brand_created", "brand", brand.id, name=brand.name)
    db.commit()
    return brand_view(brand)


@api.patch("/brands/{brand_id}", tags=["brands"])
def update_brand(brand_id: Annotated[str, PathParam(max_length=32)], body: BrandIn, db: Db) -> dict[str, Any]:
    """Replaces the brand rules. Existing content keeps the checks it was generated with until it changes."""
    brand = found(db.get(Brand, brand_id), "brand")
    for key, value in body.model_dump().items():
        setattr(brand, key, value)
    try:
        db.flush()
    except IntegrityError as exc:
        raise HTTPException(409, "a brand with this name already exists") from exc
    audit(db, "dashboard", "brand_updated", "brand", brand.id)
    db.commit()
    return brand_view(brand)


# --------------------------------------------------------------------------- #
# Images
# --------------------------------------------------------------------------- #
def _save_reference(db: Session, data: bytes, details: dict[str, Any]) -> dict[str, Any]:
    s, asset_id = get_settings(), new_id()
    try:
        technical = store_reference(data, Path(s.media_dir) / f"{asset_id}.jpg", s.max_upload_mb * 1_000_000)
    except ImageRejected as exc:
        raise HTTPException(422, str(exc)) from exc
    asset = Asset(id=asset_id, kind="reference", details=details, **technical)
    db.add(asset)
    audit(db, details["uploaded_by"], "reference_uploaded", "asset", asset_id, rights=details["rights"])
    db.commit()
    return asset_view(asset)


@api.post("/assets/reference", tags=["images"], status_code=201, dependencies=costly)
def upload_reference(db: Db, file: Annotated[UploadFile, File()],
                     rights: Annotated[Literal["own", "licensed", "synthetic"], Form()],
                     rights_confirmed: Annotated[bool, Form()],
                     reviewer: Annotated[str, Form(min_length=2, max_length=80)],
                     rights_note: Annotated[str, Form(max_length=200)] = "") -> dict[str, Any]:
    """Optional reference image. The uploader must confirm the rights to use it and to send it to the vision model."""
    if not rights_confirmed:
        raise HTTPException(422, "confirm that you may use this image and send it to the AI provider")
    limit = get_settings().max_upload_mb * 1_000_000
    return _save_reference(db, file.file.read(limit + 1), {"rights": rights, "rights_note": rights_note.strip(),
                                                           "rights_confirmed": True, "uploaded_by": reviewer.strip()})


@api.post("/assets/sample/{name}", tags=["images"], status_code=201)
def use_sample_image(name: Literal["olive-oil", "clinic-app"], body: ReviewerOnly, db: Db) -> dict[str, Any]:
    """Adds one of the bundled synthetic reference images."""
    data = (DATA_DIR / "samples" / f"{name}.png").read_bytes()
    return _save_reference(db, data, {"rights": "synthetic", "rights_note": "drawn by backend/scripts/make_samples.py",
                                      "rights_confirmed": True, "uploaded_by": body.reviewer})


@api.get("/assets/{asset_id}/file", tags=["images"], response_class=FileResponse)
def asset_file(asset_id: Id, db: Db) -> FileResponse:
    asset = found(db.get(Asset, asset_id), "image")
    if asset.status != "ready" or not asset.filename:
        raise HTTPException(404, "the image is not ready")
    path = Path(get_settings().media_dir) / asset.filename
    if not path.exists():
        raise HTTPException(404, "the image file is missing")
    return FileResponse(path, media_type=asset.media_type,
                        headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "private, max-age=3600"})


@api.post("/assets/{asset_id}/review", tags=["images"])
def review_asset(asset_id: Id, body: AssetReview, db: Db, pipe: Pipe) -> dict[str, Any]:
    asset = found(db.get(Asset, asset_id), "image")
    pipe.review_asset(db, asset, body.reviewer, body.decision)
    return asset_view(asset)


@api.post("/assets/{asset_id}/retry", tags=["images"], status_code=202, dependencies=costly)
def retry_visual(asset_id: Id, body: ReviewerOnly, background: BackgroundTasks, db: Db, pipe: Pipe) -> dict[str, Any]:
    asset = found(db.get(Asset, asset_id), "image")
    if asset.kind != "generated" or asset.status != "failed":
        raise ActionError("only a failed visual can be retried")
    asset.status, asset.error = "generating", None
    audit(db, body.reviewer, "visual_retried", "asset", asset.id)
    db.commit()
    background.add_task(pipe.render_visual, asset.id)
    return asset_view(asset)


@api.post("/campaigns/{campaign_id}/visuals", tags=["images"], status_code=202, dependencies=costly)
def create_visual(campaign_id: Id, body: VisualRequest, background: BackgroundTasks, db: Db, pipe: Pipe) -> dict[str, Any]:
    """Generate another visual from a concept of the analysis or from a custom prompt."""
    campaign = found(db.get(Campaign, campaign_id), "campaign")
    pipe.ensure_editable(campaign)
    if not imagegen.configured(get_settings()):
        raise ActionError("no image-generation model is configured")
    asset = pipe.new_visual(db, campaign, body.platform, body.concept_index, body.prompt)
    audit(db, body.reviewer, "visual_requested", "asset", asset.id, platform=body.platform)
    db.commit()
    background.add_task(pipe.render_visual, asset.id)
    return asset_view(asset)


@api.post("/campaigns/{campaign_id}/creatives", tags=["images"], status_code=201)
def create_creatives(campaign_id: Id, body: CreativeRequest, db: Db, pipe: Pipe) -> list[dict[str, Any]]:
    """Compose three ad variants (A/B/C) from the campaign copy, brand colours and an optional generated visual."""
    campaign = found(db.get(Campaign, campaign_id), "campaign")
    return [asset_view(a) for a in pipe.make_creatives(db, campaign, body.language, body.platform,
                                                       body.background_asset_id, body.reviewer)]


# --------------------------------------------------------------------------- #
# Campaigns
# --------------------------------------------------------------------------- #
@api.post("/campaigns", tags=["campaigns"], status_code=202, dependencies=costly)
def create_campaign(body: CampaignCreate, background: BackgroundTasks, db: Db, pipe: Pipe) -> dict[str, Any]:
    """Validate the brief and start the pipeline in the background."""
    found(db.get(Brand, body.brief.brand_id), "brand")
    if not pipe.providers.english.configured:
        raise HTTPException(503, "no language model is configured (see .env.example)")
    simulate = body.simulate_failure if get_settings().fault_injection_enabled else None
    campaign = Campaign(brand_id=body.brief.brand_id, title=body.brief.title, brief=body.brief.model_dump(mode="json"),
                        simulate_failure=simulate)
    db.add(campaign)
    db.flush()
    for asset_id in dict.fromkeys(body.reference_asset_ids):
        asset = found(db.get(Asset, asset_id), "reference image")
        if asset.kind != "reference" or asset.campaign_id is not None:
            raise ActionError("a reference image can only be used by the campaign it was uploaded for")
        asset.campaign_id = campaign.id
    audit(db, body.reviewer, "campaign_created", "campaign", campaign.id, brand_id=campaign.brand_id)
    db.commit()
    log.info("campaign %s queued: %s", campaign.id, redact(campaign.title, 60))
    background.add_task(pipe.process, campaign.id)
    return campaign_summary(campaign)


@api.get("/campaigns", tags=["campaigns"])
def campaigns(db: Db, status: Literal["queued", "running", "failed", "in_review", "approved"] | None = None,
              brand_id: Annotated[str | None, Query(max_length=32)] = None,
              q: Annotated[str | None, Query(max_length=80)] = None,
              limit: Annotated[int, Query(ge=1, le=100)] = 30, offset: Annotated[int, Query(ge=0)] = 0) -> dict[str, Any]:
    return list_campaigns(db, status=status, brand_id=brand_id, q=q, limit=limit, offset=offset)


@api.get("/campaigns/{campaign_id}", tags=["campaigns"])
def campaign(campaign_id: Id, db: Db) -> dict[str, Any]:
    return campaign_detail(db, found(db.get(Campaign, campaign_id), "campaign"))


@api.post("/campaigns/{campaign_id}/retry", tags=["campaigns"], status_code=202, dependencies=costly)
def retry_campaign(campaign_id: Id, body: ReviewerOnly, background: BackgroundTasks, db: Db, pipe: Pipe) -> dict[str, Any]:
    """Resume a failed campaign from the stage that failed."""
    stage = pipe.retry(db, found(db.get(Campaign, campaign_id), "campaign"), body.reviewer)
    background.add_task(pipe.process, campaign_id)
    return {"id": campaign_id, "resumed_stage": stage}


@api.post("/campaigns/{campaign_id}/approve", tags=["campaigns"])
def approve_campaign(campaign_id: Id, body: ReviewerOnly, db: Db, pipe: Pipe) -> dict[str, Any]:
    """Final sign-off: every item must have been approved or rejected by a person."""
    campaign = found(db.get(Campaign, campaign_id), "campaign")
    pipe.approve_campaign(db, campaign, body.reviewer)
    return campaign_summary(campaign)


@api.get("/campaigns/{campaign_id}/export", tags=["campaigns"])
def export_campaign(campaign_id: Id, db: Db, format: Literal["json", "md", "csv", "zip"] = "zip",
                    scope: Literal["approved", "all"] = "approved") -> Response:
    """Download files. `approved` holds only human-approved items; `all` is marked as a draft."""
    campaign = found(db.get(Campaign, campaign_id), "campaign")
    if scope == "approved" and not any(i.status == "approved" for i in campaign.items):
        raise ActionError("nothing is approved yet; approve items first or export the draft")
    if format == "json":
        content, media = json.dumps(exports.to_json(campaign, scope), ensure_ascii=False, indent=2).encode(), "application/json"
    elif format == "md":
        content, media = exports.to_markdown(campaign, scope).encode(), "text/markdown; charset=utf-8"
    elif format == "csv":
        content, media = exports.plan_csv(campaign, scope), "text/csv; charset=utf-8"
    else:
        content, media = exports.to_zip(campaign, scope, Path(get_settings().media_dir)), "application/zip"
    audit(db, "dashboard", "campaign_exported", "campaign", campaign.id, format=format, scope=scope)
    db.commit()
    name = f"{exports.slug(campaign.brand.name + ' ' + campaign.title)}{'-DRAFT' if scope == 'all' else ''}.{format}"
    return Response(content, media_type=media, headers={"Content-Disposition": f'attachment; filename="{name}"'})


# --------------------------------------------------------------------------- #
# Content items: edit, regenerate, versions, approval
# --------------------------------------------------------------------------- #
def _item(db: Session, item_id: str) -> ContentItem:
    return found(db.get(ContentItem, item_id), "content item")


@api.post("/items/{item_id}/edit", tags=["content"])
def edit_item(item_id: Id, body: ItemEdit, db: Db, pipe: Pipe) -> dict[str, Any]:
    """Save a human edit as a new version. The same schema and rule checks apply as for model output."""
    item = _item(db, item_id)
    try:
        pipe.edit_item(db, item, body.body, body.reviewer)
    except ValidationError as exc:
        raise HTTPException(422, json.loads(exc.json(include_url=False, include_context=False))) from exc
    return item_view(item)


@api.post("/items/{item_id}/regenerate", tags=["content"], dependencies=costly)
async def regenerate_item(item_id: Id, body: ItemRegenerate, db: Db, pipe: Pipe) -> dict[str, Any]:
    """Ask the writer model for a new version, optionally with an instruction, and review it again."""
    _item(db, item_id)
    db.rollback()  # do not hold a read transaction while the model works
    await pipe.regenerate_item(item_id, body.instruction, body.reviewer)
    db.expire_all()
    return item_view(_item(db, item_id))


@api.post("/items/{item_id}/restore", tags=["content"])
def restore_item(item_id: Id, body: ItemRestore, db: Db, pipe: Pipe) -> dict[str, Any]:
    item = _item(db, item_id)
    pipe.restore_version(db, item, body.version, body.reviewer)
    return item_view(item)


@api.post("/items/{item_id}/approve", tags=["content"])
def approve_item(item_id: Id, body: ItemApprove, db: Db, pipe: Pipe) -> dict[str, Any]:
    """Approve with the review checklist. Open blocking issues need an explanation."""
    item = _item(db, item_id)
    pipe.approve_item(db, item, body.reviewer, body.checklist.model_dump(), body.override_note)
    return item_view(item)


@api.post("/items/{item_id}/reject", tags=["content"])
def reject_item(item_id: Id, body: ItemReject, db: Db, pipe: Pipe) -> dict[str, Any]:
    item = _item(db, item_id)
    pipe.reject_item(db, item, body.reviewer, body.note)
    return item_view(item)


app.include_router(api)
