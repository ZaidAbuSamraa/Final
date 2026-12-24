"""The multi-stage AI pipeline, as a persistent state machine.

    vision -> analysis -> copy -> plan -> review -> revision -> visual -> (in_review: people take over)

- `campaign.stage` is the next stage to run and is committed together with the stage's output, so a failed or
  interrupted campaign resumes where it stopped and never pays twice for finished work.
- A failed model call never produces substitute text: the campaign stops as `failed` with the reason and can be retried.
  Only the image stage is optional: if it fails, the campaign still reaches people, with the failed image marked.
- Nothing here publishes anything. The pipeline ends at `in_review`.
"""
from __future__ import annotations

import asyncio
import json
import logging
import random
import re
import time
from collections import defaultdict
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from PIL import Image
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import db
from .audit import audit
from .checks import Issue, blocking, check_item, compact, full_text, merge_ai_review
from .config import Settings
from .imaging import provenance_xmp, save_jpeg
from .imaging.creative import LAYOUTS, compose, stamp
from .imaging.generate import ImageError, generate_image, model_name
from .llm import CallRecorder, ImageInput, LLMError, LLMProvider, Providers, call_structured
from .models import Asset, Brand, Campaign, ContentItem, ItemVersion, ModelCall, PipelineEvent, new_id, utcnow
from .platforms import PLATFORMS
from .prompts import (ANALYSIS_PROMPT, ARABIC_STYLE, COPY_PROMPT, ENGLISH_STYLE, HARD_RULES, IMAGE_PROMPT, IMAGE_STYLE_SUFFIX,
                      PLAN_PROMPT, REVIEW_PROMPT, REVISE_PROMPT, SECURITY, PromptTemplate, platform_rules)
from .schemas import (BODY_MODELS, CHECKLIST, STAGES, WEEK, BriefAnalysis, CampaignBrief, CopyOutput, ImageAttributes,
                      PlanOutput, ReviewOutput, RevisionOutput)
from .textutil import ARABIC_LETTER, detect_injection

log = logging.getLogger("marketing_engine.pipeline")
PLAN_PARTS = (range(1, 5), range(5, 8))
PLAN_POSITION = 200  # items are ordered: Arabic copy, English copy, plan
REVISE_BATCH = 3  # items rewritten per request
LANG_NAME = {"ar": "Arabic", "en": "English"}


class ActionError(Exception):
    """An action that is not allowed in the current state (HTTP 409)."""


class StageFailed(Exception):
    pass


def brief_of(campaign: Campaign) -> CampaignBrief:
    return CampaignBrief.model_validate(campaign.brief)


def tone_guides(analysis: dict[str, Any] | None) -> tuple[str, ...]:
    return tuple((analysis or {}).get(k) or "" for k in ("tone_guide_ar", "tone_guide_en"))


def _xml_safe(text: str) -> str:
    """User text goes inside tags in the prompt; it must not be able to close them."""
    return text.replace("<", "‹").replace(">", "›")


def style_for(languages: set[str]) -> str:
    return "\n".join(x for x, needed in ((ARABIC_STYLE, languages & {"ar", "both"}), (ENGLISH_STYLE, languages & {"en", "both"}))
                     if needed)


def prompt_context(brief: CampaignBrief, brand: Brand, attributes: list[dict[str, Any]], language: str = "both") -> dict[str, str]:
    """`language` keeps only the guidance written for that language, so one language does not leak into the other."""
    brand_doc = {"name": brand.name, "name_ar": brand.name_ar, "description": brand.description, "voice": brand.voice,
                 "do": brand.dos, "do_not": brand.donts, "banned_terms": brand.banned_terms,
                 "required_hashtags": brand.required_hashtags}
    brief_doc = brief.model_dump(mode="json", exclude={"brand_id", "facts", "offer", "title"}, exclude_defaults=False)
    if language != "both":
        brief_doc["must_include"] = [p for p in brief.must_include if bool(ARABIC_LETTER.search(p)) == (language == "ar")]
    brief_doc = {k: v for k, v in brief_doc.items() if v not in ("", [], None)}
    if language == "en":  # Arabic guidance in the brand kit pulls the English writer into Arabic
        brand_doc = {k: [x for x in v if not ARABIC_LETTER.search(x) and "arabic" not in x.lower()] if isinstance(v, list) else v
                     for k, v in brand_doc.items() if k != "name_ar"}
        brief_doc.pop("product_name_ar", None)
    images = "\n".join(f"- seen in reference image: {compact(a)}" for a in attributes) or "none"
    return {
        "brand": _xml_safe(compact(brand_doc)),
        "brief": _xml_safe(compact(brief_doc)),
        "facts": _xml_safe("\n".join(f"[{k}] {v}" for k, v in brief.fact_list.items())),
        "images": _xml_safe(images) + ("\nUse image details only to describe appearance; they are not product claims."
                                       if attributes else ""),
    }


class Pipeline:
    def __init__(self, settings: Settings, providers: Providers):
        self.settings = settings
        self.providers = providers
        self._locks: dict[str, asyncio.Lock] = defaultdict(asyncio.Lock)
        self._slots = asyncio.Semaphore(settings.max_concurrent_campaigns)
        self._stages: dict[str, Callable[[str], Awaitable[str]]] = {
            "vision": self._vision, "analysis": self._analysis, "copy": self._copy, "plan": self._plan,
            "review": self._review, "revision": self._revision, "visual": self._visual,
        }

    # ------------------------------------------------------------------ #
    # Runner
    # ------------------------------------------------------------------ #
    async def process(self, campaign_id: str) -> str:
        """Run the remaining stages. Returns the final status."""
        async with self._locks[campaign_id], self._slots:
            with db.SessionLocal() as s:
                campaign = s.get(Campaign, campaign_id)
                if campaign is None or campaign.status not in ("queued", "running"):
                    return campaign.status if campaign else "missing"
                campaign.status, campaign.error = "running", None
                s.commit()
                stage = campaign.stage
            for name in STAGES[STAGES.index(stage):]:
                if not await self._run_stage(campaign_id, name):
                    return "failed"
            with db.SessionLocal() as s:
                campaign = s.get(Campaign, campaign_id)
                campaign.status = "in_review"
                audit(s, "system", "campaign_ready_for_review", "campaign", campaign_id)
                s.commit()
            return "in_review"

    async def _run_stage(self, campaign_id: str, name: str) -> bool:
        self._event(campaign_id, name, "started")
        started = time.perf_counter()
        try:
            message = await self._stages[name](campaign_id)
        except Exception as exc:  # noqa: BLE001 - any stage error must leave a resumable, explained state
            known = isinstance(exc, (LLMError, StageFailed))
            if not known:
                log.exception("stage %s failed unexpectedly", name)
            reason = str(exc) if known else f"internal error ({type(exc).__name__})"
            with db.SessionLocal() as s:
                campaign = s.get(Campaign, campaign_id)
                campaign.status, campaign.error = "failed", f"{name}: {reason}"
                audit(s, "system", "campaign_failed", "campaign", campaign_id, stage=name, reason=reason)
                s.commit()
            self._event(campaign_id, name, "failed", reason, started=started)
            return False
        following = STAGES[STAGES.index(name) + 1] if name != STAGES[-1] else "done"
        with db.SessionLocal() as s:
            s.get(Campaign, campaign_id).stage = following
            s.commit()
        skipped = message.startswith("skipped")
        self._event(campaign_id, name, "skipped" if skipped else "completed", message, started=started)
        return True

    def _event(self, campaign_id: str, stage: str, status: str, message: str = "", *, started: float | None = None,
               **details: Any) -> None:
        with db.SessionLocal() as s:
            s.add(PipelineEvent(campaign_id=campaign_id, stage=stage, status=status, message=message[:500],
                                details=details,
                                duration_ms=int((time.perf_counter() - started) * 1000) if started else None))
            s.commit()

    def _recorder(self, campaign_id: str | None) -> CallRecorder:
        def sink(record: dict[str, Any]) -> None:
            with db.SessionLocal() as s:
                s.add(ModelCall(campaign_id=campaign_id, **record))
                s.commit()
        return CallRecorder(sink=sink)

    async def _call(self, provider: LLMProvider, prompt: PromptTemplate, variables: dict[str, Any], output, *,
                    campaign_id: str, purpose: str, max_tokens: int, fail: bool = False, images=None, context=None,
                    interactive: bool = False):
        s = self.settings
        return await call_structured(
            provider, prompt, {"security": SECURITY, **variables}, output, purpose=purpose,
            recorder=self._recorder(campaign_id), max_tokens=max_tokens, images=images, context=context, fail=fail,
            max_attempts=s.stage_max_attempts, backoff_s=s.retry_backoff_s,
            max_waits=2 if interactive else s.max_rate_limit_waits,
            max_wait_s=min(20.0, s.max_rate_limit_wait_s) if interactive else s.max_rate_limit_wait_s)

    def _fail(self, campaign: Campaign, stage: str) -> bool:
        return self.settings.fault_injection_enabled and campaign.simulate_failure == stage

    def media(self, filename: str) -> Path:
        return Path(self.settings.media_dir) / filename

    def _load(self, s: Session, campaign_id: str, language: str = "both") -> tuple[Campaign, CampaignBrief, dict[str, str]]:
        campaign = s.get(Campaign, campaign_id)
        brief = brief_of(campaign)
        attributes = [a.attributes for a in campaign.assets if a.kind == "reference" and a.attributes]
        return campaign, brief, prompt_context(brief, campaign.brand, attributes, language)

    # ------------------------------------------------------------------ #
    # Stages
    # ------------------------------------------------------------------ #
    async def _vision(self, campaign_id: str) -> str:
        with db.SessionLocal() as s:
            campaign = s.get(Campaign, campaign_id)
            product, fail = campaign.brief["product_name"], self._fail(campaign, "vision")
            todo = [(a.id, a.filename, a.media_type) for a in campaign.assets if a.kind == "reference" and not a.attributes]
        if not todo:
            return "skipped: no new reference images"
        for asset_id, filename, media_type in todo:
            data = await asyncio.to_thread(self.media(filename).read_bytes)
            seen: ImageAttributes = await self._call(
                self.providers.vision, IMAGE_PROMPT, {"product": _xml_safe(product)}, ImageAttributes,
                campaign_id=campaign_id, purpose="vision", max_tokens=900, images=[ImageInput(media_type, data)], fail=fail)
            attributes = seen.model_dump()
            suspicious = [t for t in seen.visible_text if detect_injection(t)]
            attributes["visible_text"] = [t for t in seen.visible_text if t not in suspicious]
            with db.SessionLocal() as s:
                s.get(Asset, asset_id).attributes = attributes
                s.commit()
            if suspicious:
                self._event(campaign_id, "vision", "warning",
                            "text in the image looks like instructions to the AI; it was ignored", quote=suspicious[0][:200])
        return f"{len(todo)} reference image(s) described by {self.providers.vision.model}"

    async def _analysis(self, campaign_id: str) -> str:
        with db.SessionLocal() as s:
            campaign, brief, context = self._load(s, campaign_id)
            fail = self._fail(campaign, "analysis")
        injected = detect_injection(" \n".join([brief.description, brief.audience, brief.title, *brief.facts,
                                                *brief.constraints, brief.offer, *brief.must_include]))
        if injected:
            self._event(campaign_id, "analysis", "warning",
                        "the brief contains text that looks like instructions to the AI; it is treated as data", quote=injected[0])
        analysis: BriefAnalysis = await self._call(self.providers.english, ANALYSIS_PROMPT, context, BriefAnalysis,
                                                   campaign_id=campaign_id, purpose="analysis", max_tokens=2000, fail=fail)
        with db.SessionLocal() as s:
            s.get(Campaign, campaign_id).analysis = analysis.model_dump()
            s.commit()
        return f"{len(analysis.key_messages)} key messages, {len(analysis.visual_concepts)} visual concepts"

    @staticmethod
    def _analysis_text(analysis: dict[str, Any], languages: list[str]) -> str:
        keep = {k: analysis[k] for k in ("audience_insight", "key_messages", "angles", "risks")}
        keep.update({f"tone_{lang}": analysis[f"tone_guide_{lang}"] for lang in languages})
        return _xml_safe(compact(keep))

    async def _copy(self, campaign_id: str) -> str:
        with db.SessionLocal() as s:
            campaign, brief, context = self._load(s, campaign_id)
            analysis, fail = campaign.analysis, self._fail(campaign, "copy")
            done = {i.language for i in campaign.items if i.kind == "headlines"}
        for lang in [x for x in brief.languages if x not in done]:
            writer = self.providers.writer(lang)
            with db.SessionLocal() as s:
                context = self._load(s, campaign_id, lang)[2]
            out: CopyOutput = await self._call(
                writer, COPY_PROMPT,
                {**context, "analysis": self._analysis_text(analysis, [lang]), "language_name": LANG_NAME[lang],
                 "platform_rules": platform_rules(brief.platforms), "hard_rules": HARD_RULES,
                 "style": style_for({lang})},
                CopyOutput, campaign_id=campaign_id, purpose=f"copy_{lang}", max_tokens=1500 + 550 * len(brief.platforms), fail=fail,
                context={"platforms": brief.platforms})
            rows = [("headlines", None, out.headlines), ("description", None, out.description), ("ctas", None, out.ctas)]
            order = {p: i for i, p in enumerate(brief.platforms)}
            for c in sorted(out.captions, key=lambda c: order[c.platform]):
                rows.append(("caption", c.platform, c))
            base = 0 if lang == "ar" else 100
            with db.SessionLocal() as s:  # one commit per language: a later failure keeps the finished one
                campaign = s.get(Campaign, campaign_id)
                for n, (kind, platform, body) in enumerate(rows):
                    key = f"{kind}.{lang}" + (f".{platform}" if platform else "")
                    item = ContentItem(campaign_id=campaign_id, key=key, kind=kind, language=lang, platform=platform,
                                       position=base + n)
                    s.add(item)
                    s.flush()
                    self._add_version(s, campaign, item, body.model_dump(exclude={"platform"}), source="generated",
                                      author=writer.model)
                s.commit()
        return f"copy written in {' and '.join(LANG_NAME[x] for x in brief.languages)} for {', '.join(brief.platforms)}"

    async def _plan(self, campaign_id: str) -> str:
        with db.SessionLocal() as s:
            campaign, brief, context = self._load(s, campaign_id)
            analysis, fail = campaign.analysis, self._fail(campaign, "plan")
        langs, writer = brief.languages, self.providers.writer(brief.language)
        rule = ("Fill both ar and en for every day with the same idea, each written natively." if len(langs) == 2 else
                f"Fill only {langs[0]}; set {'en' if langs[0] == 'ar' else 'ar'} to null.")

        async def write(days: list[int]) -> None:
            with db.SessionLocal() as s:
                done = {i.position - PLAN_POSITION: i.current.body for i in s.get(Campaign, campaign_id).items if i.kind == "plan_day"}
            calendar = {d: brief.platforms[(d - 1) % len(brief.platforms)] for d in days}
            earlier = [f"day {d}: " + " / ".join(b[x]["theme"] for x in ("ar", "en") if b.get(x)) for d, b in sorted(done.items())]
            plan: PlanOutput = await self._call(
                writer, PLAN_PROMPT,
                {**context, "analysis": self._analysis_text(analysis, langs), "hard_rules": HARD_RULES, "style": style_for(set(langs)),
                 "platform_rules": platform_rules(sorted(set(calendar.values()), key=brief.platforms.index)), "language_rule": rule,
                 "calendar": "\n".join(f"day {d}: {p}, role: {WEEK[d - 1]}" for d, p in calendar.items()),
                 "already_planned": _xml_safe("\n".join(earlier)) or "nothing yet"},
                PlanOutput, campaign_id=campaign_id, purpose="plan", max_tokens=600 + 200 * len(langs) * len(calendar), fail=fail,
                context={"calendar": calendar, "languages": langs})
            with db.SessionLocal() as s:
                campaign = s.get(Campaign, campaign_id)
                for day in plan.days:
                    item = ContentItem(campaign_id=campaign_id, key=f"plan_day.{day.day}", kind="plan_day",
                                       language=brief.language, platform=day.platform, position=PLAN_POSITION + day.day)
                    s.add(item)
                    s.flush()
                    self._add_version(s, campaign, item, day.model_dump(), source="generated", author=writer.model)
                s.commit()

        with db.SessionLocal() as s:
            finished = {i.position - PLAN_POSITION for i in s.get(Campaign, campaign_id).items if i.kind == "plan_day"}
        for part in PLAN_PARTS:  # two short answers instead of one long one; finished days survive a later failure
            if missing := [d for d in part if d not in finished]:
                await self._in_parts(missing, write)
        return "seven days planned"

    async def _review(self, campaign_id: str) -> str:
        with db.SessionLocal() as s:
            campaign, brief, _ = self._load(s, campaign_id)
            fail = self._fail(campaign, "review")
            pending = [i.key for i in campaign.items if i.current.scores is None]
        await self._ai_review(campaign_id, pending, fail=fail)
        with db.SessionLocal() as s:
            issues = [i for item in s.get(Campaign, campaign_id).items for i in item.current.issues]
        return (f"{len(pending)} items checked by the rules and by the model that did not write them: "
                f"{len(blocking(issues))} blocking, {len(issues) - len(blocking(issues))} warnings")

    async def _ai_review(self, campaign_id: str, keys: list[str], *, fail: bool = False, interactive: bool = False) -> None:
        """Second-model review of the current versions. Rule issues stay; AI findings and scores are added.

        One request per writer group (Arabic / English / plan): it goes to the model that did not write the text, and
        stays inside free-tier tokens-per-minute limits.
        """
        plan = [k for k in keys if k.startswith("plan_day")]
        copy = [k for k in keys if k not in plan]
        for language, group in (("ar", [k for k in copy if ".ar" in k]), ("en", [k for k in copy if ".en" in k]), ("plan", plan)):
            if group:
                await self._in_parts(group, lambda part, language=language: self._ai_review_group(
                    campaign_id, part, language, fail=fail, interactive=interactive))

    @staticmethod
    async def _in_parts(keys: list[Any], work: Callable[[list[Any]], Awaitable[Any]]) -> list[Any]:
        """Run `work` for all keys; if the answer does not fit in one response, halve the list and try again."""
        try:
            return [await work(keys)]
        except LLMError as exc:
            if not exc.truncated or len(keys) < 2:
                raise
        half = (len(keys) + 1) // 2
        return await Pipeline._in_parts(keys[:half], work) + await Pipeline._in_parts(keys[half:], work)

    async def _ai_review_group(self, campaign_id: str, keys: list[str], group: str, *, fail: bool, interactive: bool) -> None:
        with db.SessionLocal() as s:
            campaign, brief, context = self._load(s, campaign_id, group if group != "plan" else "both")
            reviewer = self.providers.reviewer(group if group != "plan" else brief.language)
            items = [i for i in campaign.items if i.key in keys]
            content = "\n".join(f"### {i.key}" + (f" ({i.platform})" if i.platform else "") + "\n"
                                + _xml_safe(full_text(i.kind, i.language, i.current.body)) for i in items)
            brief_doc = json.loads(context["brief"])
            brief_doc.pop("must_include", None)  # checked in code, word for word
            context["brief"] = _xml_safe(json.dumps(brief_doc, ensure_ascii=False))
        out: ReviewOutput = await self._call(
            reviewer, REVIEW_PROMPT,
            {**context, "checklist": "\n".join(f"- {k}: {v}" for k, v in CHECKLIST.items()), "content": content},
            ReviewOutput, campaign_id=campaign_id, purpose="review", max_tokens=min(3000, 900 + 200 * len(items)),
            fail=fail, interactive=interactive)
        reviews = {r.key.strip("# ").split(" ")[0]: r for r in out.reviews}
        missing, dropped_total = [], 0
        with db.SessionLocal() as s:
            for item in s.get(Campaign, campaign_id).items:
                if item.key not in keys:
                    continue
                version, review = item.current, reviews.get(item.key)
                if review is None:
                    missing.append(item.key)
                    version.issues = [*version.issues, _not_reviewed("the reviewer model skipped this item")]
                    continue
                found, dropped = merge_ai_review(review, full_text(item.kind, item.language, version.body))
                dropped_total += dropped
                scores = review.scores.model_dump()
                for name, score in scores.items():
                    if score < self.settings.min_review_score and not any(f["checklist"] == name for f in found):
                        found.append({"code": "low_score", "severity": "block", "checklist": name, "field": "text",
                                      "message": f"the AI reviewer scored {name.replace('_', ' ')} {score}/5",
                                      "quote": "", "source": "ai"})
                    elif score < self.settings.min_review_score:
                        found = [{**f, "severity": "block"} if f["checklist"] == name else f for f in found]
                version.issues = [i for i in version.issues if i["source"] != "ai"] + found
                version.scores = scores
            s.commit()
        if missing or dropped_total:
            self._event(campaign_id, "review", "warning",
                        f"{len(missing)} item(s) not scored, {dropped_total} finding(s) dropped (quote not in the text)",
                        missing=missing)

    async def _revision(self, campaign_id: str) -> str:
        revised_total = 0
        for round_no in range(1, self.settings.max_revision_rounds + 1):
            with db.SessionLocal() as s:
                keys = [i.key for i in s.get(Campaign, campaign_id).items if blocking(i.current.issues)
                        and not any(x["code"] == "revision_failed" for x in i.current.issues)]
            if not keys:
                break
            changed: list[str] = []
            english = [k for k in keys if ".en" in k]
            for group in (english, [k for k in keys if k not in english]):  # one writer model per request
                for start in range(0, len(group), REVISE_BATCH):
                    for done in await self._in_parts(group[start:start + REVISE_BATCH],
                                                     lambda part: self._revise(campaign_id, part, source="revised")):
                        changed += done
            revised_total += len(changed)
            self._event(campaign_id, "revision", "warning" if len(changed) < len(keys) else "completed",
                        f"round {round_no}: {len(changed)} of {len(keys)} items rewritten", keys=keys)
            if changed:
                await self._ai_review(campaign_id, changed)
        with db.SessionLocal() as s:
            left = [i.key for i in s.get(Campaign, campaign_id).items if blocking(i.current.issues)]
        if not revised_total and not left:
            return "skipped: nothing needed a revision"
        return f"{revised_total} revision(s); " + (f"still blocked, for a person to decide: {', '.join(left)}" if left
                                                   else "no blocking issue is left")

    async def _revise(self, campaign_id: str, keys: list[str], *, source: str, instruction: str = "",
                      author: str | None = None, interactive: bool = False) -> list[str]:
        """Rewrite items with the writer model; returns the keys that got a new version."""
        with db.SessionLocal() as s:
            campaign, brief, _ = self._load(s, campaign_id)
            items = [i for i in campaign.items if i.key in keys]
            content = [{"key": i.key, "platform": i.platform, "body": i.current.body,
                        "problems": [f"{x['field']}: {x['message']}" + (f" (“{x['quote']}”)" if x["quote"] else "")
                                     for x in i.current.issues]} for i in items]
            languages = {i.language for i in items}
            language = languages.pop() if len(languages) == 1 else "both"
            context = prompt_context(brief, campaign.brand, [a.attributes for a in campaign.assets
                                                             if a.kind == "reference" and a.attributes], language)
            writer = self.providers.writer(language)
            platforms = [p for p in brief.platforms if any(i.platform == p for i in items)] or brief.platforms
        out: RevisionOutput = await self._call(
            writer, REVISE_PROMPT,
            {**context, "content": _xml_safe(json.dumps(content, ensure_ascii=False)),
             "instruction": _xml_safe(instruction) or "none", "platform_rules": platform_rules(platforms),
             "hard_rules": HARD_RULES, "style": style_for({language})},
            RevisionOutput, campaign_id=campaign_id, purpose="regenerate" if source == "regenerated" else "revision",
            max_tokens=700 + 400 * len(items), interactive=interactive)
        results, changed = {r.key: r.body for r in out.items}, []
        with db.SessionLocal() as s:
            campaign = s.get(Campaign, campaign_id)
            for item in [i for i in campaign.items if i.key in keys]:
                body, reason = results.get(item.key), "the model did not return this item"
                if body is not None:
                    try:
                        body = validate_body(item, body, brief)
                    except (ValidationError, ActionError) as exc:
                        body, reason = None, f"the rewritten item was invalid: {_short(exc)}"
                if body is None:
                    current = item.current
                    current.issues = [*current.issues, {"code": "revision_failed", "severity": "warn", "checklist": "format",
                                                        "field": "post", "message": reason, "quote": "", "source": "rule"}]
                    continue
                note = instruction or "; ".join(x["message"] for x in blocking(item.current.issues))
                self._add_version(s, campaign, item, body, source=source, author=writer.model,
                                  instruction=(f"{author}: " if author else "") + note[:600])
                changed.append(item.key)
            s.commit()
        return changed

    async def _visual(self, campaign_id: str) -> str:
        with db.SessionLocal() as s:
            campaign = s.get(Campaign, campaign_id)
            if any(a.kind == "generated" and a.status == "ready" for a in campaign.assets):
                return "skipped: a visual already exists"
            if self.settings.image_provider == "none":
                return "skipped: image generation is turned off"
            fail = self._fail(campaign, "visual")
            asset = self.new_visual(s, campaign, campaign.brief["platforms"][0], 0)
            asset_id = asset.id
            s.commit()
        ok = await self.render_visual(asset_id, fail=fail)
        return "visual generated and labelled as AI-generated" if ok else \
            "skipped: the image model failed; the campaign continues without a visual (retry it on the Visuals tab)"

    # ------------------------------------------------------------------ #
    # Versions
    # ------------------------------------------------------------------ #
    def _add_version(self, s: Session, campaign: Campaign, item: ContentItem, body: dict[str, Any], *, source: str,
                     author: str, instruction: str | None = None) -> ItemVersion:
        """Every change is a new version with its own checks. Changed content always needs a new approval."""
        issues: list[Issue] = check_item(item.kind, item.language, item.platform, body, brief_of(campaign), campaign.brand,
                                         tone_guides(campaign.analysis))
        version = ItemVersion(item_id=item.id, version=max((v.version for v in item.versions), default=0) + 1, body=body,
                              source=source, author=author, instruction=instruction, issues=issues)
        item.versions.append(version)
        item.current_version = version.version
        item.status, item.reviewed_by, item.reviewed_at = "pending", None, None
        item.human_checklist, item.review_note = None, None
        if campaign.status == "approved":
            campaign.status, campaign.approved_at, campaign.approved_by = "in_review", None, None
        return version

    # ------------------------------------------------------------------ #
    # Human actions on content
    # ------------------------------------------------------------------ #
    def edit_item(self, s: Session, item: ContentItem, body: dict[str, Any], reviewer: str) -> ItemVersion:
        self.ensure_editable(item.campaign)
        body = validate_body(item, body, brief_of(item.campaign))
        if body == item.current.body:
            raise ActionError("nothing changed")
        version = self._add_version(s, item.campaign, item, body, source="edited", author=reviewer)
        audit(s, reviewer, "item_edited", "content_item", item.id, key=item.key, version=version.version)
        s.commit()
        return version

    def restore_version(self, s: Session, item: ContentItem, number: int, reviewer: str) -> ItemVersion:
        self.ensure_editable(item.campaign)
        old = next((v for v in item.versions if v.version == number), None)
        if old is None:
            raise ActionError(f"version {number} does not exist")
        if number == item.current_version:
            raise ActionError("this is already the current version")
        version = self._add_version(s, item.campaign, item, dict(old.body), source="restored", author=reviewer,
                                    instruction=f"restored from version {number}")
        version.scores = old.scores
        version.issues = version.issues + [i for i in old.issues if i["source"] == "ai"]
        audit(s, reviewer, "item_restored", "content_item", item.id, key=item.key, from_version=number)
        s.commit()
        return version

    async def regenerate_item(self, item_id: str, instruction: str, reviewer: str) -> int:
        with db.SessionLocal() as s:
            item = s.get(ContentItem, item_id)
            self.ensure_editable(item.campaign)
            campaign_id, key = item.campaign_id, item.key
        async with self._locks[campaign_id]:
            changed = await self._revise(campaign_id, [key], source="regenerated", author=reviewer, interactive=True,
                                         instruction=instruction or "Write a clearly different alternative with a new angle.")
            if not changed:
                raise LLMError("the model did not return a usable version; the current text is unchanged")
            try:
                await self._ai_review(campaign_id, [key], interactive=True)
            except LLMError as exc:  # the new text is kept; the reviewer sees that only the rules checked it
                with db.SessionLocal() as s:
                    version = s.get(ContentItem, item_id).current
                    version.issues = [*version.issues, _not_reviewed(str(exc))]
                    s.commit()
        with db.SessionLocal() as s:
            version = s.get(ContentItem, item_id).current_version
            audit(s, reviewer, "item_regenerated", "content_item", item_id, key=key, instruction=instruction or None,
                  version=version)
            s.commit()
            return version

    def approve_item(self, s: Session, item: ContentItem, reviewer: str, checklist: dict[str, bool], override: str) -> None:
        self.ensure_editable(item.campaign)
        unticked = [k for k, v in checklist.items() if not v]
        if unticked:
            raise ActionError("complete the checklist before approving: " + ", ".join(unticked))
        blocked = blocking(item.current.issues)
        if blocked and len(override) < 5:
            raise ActionError(f"{len(blocked)} blocking issue(s) are open: fix them, or explain why they do not apply")
        item.status, item.reviewed_by, item.reviewed_at = "approved", reviewer, utcnow()
        item.human_checklist, item.review_note = checklist, override or None
        audit(s, reviewer, "item_approved", "content_item", item.id, key=item.key, version=item.current_version,
              overridden=[b["code"] for b in blocked] or None, override_note=override or None)
        s.commit()

    def reject_item(self, s: Session, item: ContentItem, reviewer: str, note: str) -> None:
        self.ensure_editable(item.campaign)
        item.status, item.reviewed_by, item.reviewed_at, item.review_note = "rejected", reviewer, utcnow(), note
        item.human_checklist = None
        if item.campaign.status == "approved":
            item.campaign.status, item.campaign.approved_at, item.campaign.approved_by = "in_review", None, None
        audit(s, reviewer, "item_rejected", "content_item", item.id, key=item.key, version=item.current_version, note=note)
        s.commit()

    def approve_campaign(self, s: Session, campaign: Campaign, reviewer: str) -> None:
        if campaign.status != "in_review":
            raise ActionError(f"the campaign is {campaign.status.replace('_', ' ')}, not in review")
        waiting = [i.key for i in campaign.items if i.status == "pending"]
        if waiting:
            raise ActionError(f"{len(waiting)} item(s) still need a decision: {', '.join(waiting[:5])}")
        if not any(i.status == "approved" for i in campaign.items):
            raise ActionError("no item is approved")
        campaign.status, campaign.approved_at, campaign.approved_by = "approved", utcnow(), reviewer
        audit(s, reviewer, "campaign_approved", "campaign", campaign.id,
              rejected_items=[i.key for i in campaign.items if i.status == "rejected"] or None)
        s.commit()

    def retry(self, s: Session, campaign: Campaign, reviewer: str) -> str:
        if campaign.status != "failed":
            raise ActionError("only a failed campaign can be retried")
        campaign.status, campaign.error, campaign.simulate_failure = "queued", None, None
        audit(s, reviewer, "campaign_retried", "campaign", campaign.id, stage=campaign.stage)
        s.commit()
        return campaign.stage

    @staticmethod
    def ensure_editable(campaign: Campaign) -> None:
        if campaign.status not in ("in_review", "approved"):
            raise ActionError(f"the campaign is {campaign.status}; content can be changed once the pipeline has finished")

    # ------------------------------------------------------------------ #
    # Visuals
    # ------------------------------------------------------------------ #
    def new_visual(self, s: Session, campaign: Campaign, platform: str, concept_index: int, prompt: str = "") -> Asset:
        concepts = (campaign.analysis or {}).get("visual_concepts") or []
        if not prompt and concept_index >= len(concepts):
            raise ActionError("this visual concept does not exist")
        concept = {"title": "Custom prompt", "prompt": prompt} if prompt else concepts[concept_index]
        names = [campaign.brand.name, campaign.brand.name_ar, campaign.brief["product_name"]]
        text = concept["prompt"]
        for name in filter(None, names):  # the image provider never needs to learn whose campaign this is
            text = re.sub(re.escape(name), "the product", text, flags=re.IGNORECASE)
        w, h = PLATFORMS[platform].creative_size
        scale = 1024 / max(w, h)
        asset = Asset(id=new_id(), campaign_id=campaign.id, kind="generated", status="generating", ai_generated=True,
                      details={"concept": concept["title"], "prompt": f"{text.rstrip('. ')}. {IMAGE_STYLE_SUFFIX}",
                               "platform": platform, "seed": random.randint(1, 2**31 - 1),
                               "requested_size": [int(w * scale) // 8 * 8, int(h * scale) // 8 * 8],
                               "provider": self.settings.image_provider, "model": model_name(self.settings)})
        s.add(asset)
        return asset

    async def render_visual(self, asset_id: str, *, fail: bool = False) -> bool:
        s_ = self.settings
        with db.SessionLocal() as s:
            asset = s.get(Asset, asset_id)
            details, campaign_id = dict(asset.details), asset.campaign_id
        width, height = details["requested_size"]
        recorder, error, result = self._recorder(campaign_id), "", None
        for attempt in range(1, s_.stage_max_attempts + 1):
            record = {"purpose": "image_generation", "provider": s_.image_provider, "model": model_name(s_),
                      "prompt_name": "visual_concept", "prompt_version": ANALYSIS_PROMPT.version,
                      "prompt_hash": ANALYSIS_PROMPT.hash, "input_tokens": 0, "output_tokens": 0,
                      "estimated_cost_usd": 0.0 if s_.image_provider == "pollinations" else None}
            try:
                result = await generate_image(s_, details["prompt"], width, height, details["seed"], fail=fail)
                recorder.add(**record, ok=True, error=None, latency_ms=result.latency_ms)
                break
            except ImageError as exc:
                error = str(exc)
                recorder.add(**record, ok=False, error=error, latency_ms=exc.latency_ms)
                if not exc.retryable or attempt == s_.stage_max_attempts:
                    break
                await asyncio.sleep(s_.retry_backoff_s * attempt * 3)
        with db.SessionLocal() as s:
            asset = s.get(Asset, asset_id)
            if result is None:
                asset.status, asset.error = "failed", error
                s.commit()
                return False
            clean_name = f"{asset_id}_clean.jpg"
            meta = await asyncio.to_thread(self._store_generated, result.image, asset_id, clean_name, details)
            for key, value in meta.items():
                setattr(asset, key, value)
            asset.details = {**details, "background_file": clean_name,
                             "note": "Illustrative AI-generated scene. It is not a photograph of the actual product."}
            asset.status, asset.error = "ready", None
            s.commit()
        return True

    def _store_generated(self, image: Image.Image, asset_id: str, clean_name: str, details: dict[str, Any]) -> dict:
        xmp = provenance_xmp("trainedAlgorithmicMedia", f"AI-generated image ({details['model']}). Not a product photograph.")
        save_jpeg(image, self.media(clean_name), xmp=xmp)  # unlabelled copy: only used inside composed ads
        labelled = image.copy()
        stamp(labelled)
        return save_jpeg(labelled, self.media(f"{asset_id}.jpg"), xmp=xmp)

    def make_creatives(self, s: Session, campaign: Campaign, language: str, platform: str, background_id: str | None,
                       reviewer: str) -> list[Asset]:
        """Three ad variants: headline 1/2/3 x layout. They reuse the current (reviewed) copy."""
        self.ensure_editable(campaign)
        items = {i.key: i for i in campaign.items}
        headlines, ctas = items.get(f"headlines.{language}"), items.get(f"ctas.{language}")
        if headlines is None or ctas is None:
            raise ActionError("the campaign has no copy in this language")
        if any(blocking(i.current.issues) and i.status != "approved" for i in (headlines, ctas)):
            raise ActionError("resolve the blocking issues in the headlines and calls to action first")
        background = None
        if background_id:
            source = s.get(Asset, background_id)
            if source is None or source.campaign_id != campaign.id or source.kind != "generated" or source.status != "ready":
                raise ActionError("the background must be a finished visual of this campaign")
            background = Image.open(self.media(source.details["background_file"]))
        brand, out = campaign.brand, []
        for n, layout in enumerate(LAYOUTS):
            headline = headlines.current.body["variants"][n]
            cta = ctas.current.body["variants"][n]
            image = compose(layout=layout, size=PLATFORMS[platform].creative_size, language=language, headline=headline,
                            cta=cta, brand_name=brand.name_ar if language == "ar" else brand.name, colors=brand.colors,
                            background=background)
            asset_id = new_id()
            note = "Ad creative composed from campaign copy" + (" over an AI-generated image" if background else "")
            xmp = provenance_xmp("compositeWithTrainedAlgorithmicMedia" if background else "digitalCreation", note)
            meta = save_jpeg(image, self.media(f"{asset_id}.jpg"), xmp=xmp)
            asset = Asset(id=asset_id, campaign_id=campaign.id, kind="creative", ai_generated=background is not None, **meta,
                          details={"variant": "ABC"[n], "layout": layout, "language": language, "platform": platform,
                                   "headline": headline, "cta": cta, "background_asset_id": background_id, "note": note,
                                   "copy_versions": {i.key: i.current_version for i in (headlines, ctas)}})
            s.add(asset)
            out.append(asset)
        audit(s, reviewer, "creatives_composed", "campaign", campaign.id, language=language, platform=platform)
        s.commit()
        return out

    def review_asset(self, s: Session, asset: Asset, reviewer: str, decision: str) -> None:
        if asset.kind == "reference":
            raise ActionError("reference images are input, they are not approved or exported")
        if asset.status != "ready":
            raise ActionError("the image is not ready")
        asset.approval, asset.reviewed_by = decision, reviewer
        audit(s, reviewer, f"asset_{decision}", "asset", asset.id, campaign_id=asset.campaign_id, kind=asset.kind)
        s.commit()


def _not_reviewed(reason: str) -> Issue:
    return {"code": "ai_review_missing", "severity": "warn", "checklist": "accuracy", "field": "text",
            "message": f"only the rule checks ran; read this item carefully ({reason})", "quote": "", "source": "rule"}


def _short(exc: Exception) -> str:
    if isinstance(exc, ValidationError):
        return "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors()[:3])
    return str(exc)


def validate_body(item: ContentItem, body: dict[str, Any], brief: CampaignBrief) -> dict[str, Any]:
    """The same schema for model output, revisions and human edits."""
    model = BODY_MODELS[item.kind]
    parsed = model.model_validate(body, context={"languages": brief.languages}).model_dump()
    if item.kind == "plan_day":
        current = item.current.body
        if parsed["day"] != current["day"] or parsed["platform"] != current["platform"]:
            raise ActionError("the day and platform of a plan entry cannot be changed")
    return parsed


def interrupted(s: Session) -> list[str]:
    """Campaigns that were queued or running when the server stopped."""
    return list(s.scalars(select(Campaign.id).where(Campaign.status.in_(("queued", "running"))).order_by(Campaign.created_at)))
