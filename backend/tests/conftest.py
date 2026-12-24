"""Fixtures: isolated SQLite and media folder per test, no network, and scripted models.

Environment variables override the developer's .env, so tests never use a real key or a real image provider.
"""
from __future__ import annotations

import io
import json
import os
import re
from pathlib import Path

import pytest

os.environ.update({
    "APP_ENV": "test", "APP_API_KEY": "", "LLM_PROVIDER": "mock", "OPENAI_COMPAT_API_KEY": "", "ANTHROPIC_API_KEY": "",
    "IMAGE_PROVIDER": "pollinations", "IMAGE_BASE_URL": "https://image.test", "IMAGE_API_KEY": "", "IMAGE_MODEL": "",
    "ALLOW_FAULT_INJECTION": "true", "RETRY_BACKOFF_S": "0", "RATE_LIMIT_PER_MINUTE": "1000", "STAGE_MAX_ATTEMPTS": "3",
    "MAX_REVISION_ROUNDS": "2", "MIN_REVIEW_SCORE": "3", "MAX_UPLOAD_MB": "5", "MAX_CONCURRENT_CAMPAIGNS": "1",
})

from PIL import Image  # noqa: E402

from app import db  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.llm import MockProvider, Providers  # noqa: E402
from app.models import Asset, Brand, Campaign, new_id  # noqa: E402
from app.pipeline import Pipeline  # noqa: E402
from app.schemas import CampaignBrief  # noqa: E402
from app.security import rate_limiter  # noqa: E402
from app.seed import DATA_DIR, seed  # noqa: E402

SAMPLES = {b["key"]: b["brief"] for b in json.loads((DATA_DIR / "sample_briefs.json").read_text(encoding="utf-8"))}


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("MEDIA_DIR", str(tmp_path / "media"))
    get_settings.cache_clear()
    db.reset_engine(f"sqlite:///{(tmp_path / 'test.db').as_posix()}")
    db.init_db()
    seed()
    rate_limiter.reset()
    yield
    get_settings.cache_clear()


@pytest.fixture
def settings():
    return get_settings()


def jpeg(size=(256, 320), color="#7a8b4f") -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, "JPEG")
    return buf.getvalue()


@pytest.fixture(autouse=True)
def image_model(respx_mock):
    """Every test sees a working fake image provider; a test can replace `side_effect`. Any other URL fails."""
    import httpx
    respx_mock._assert_all_called = False
    return respx_mock.get(url__startswith="https://image.test/prompt/").mock(
        side_effect=lambda request: httpx.Response(200, content=jpeg()))


# ----------------------------------------------------------------------------- scripted models
def _between(text: str, tag: str) -> str:
    return text.split(f"<{tag}>", 1)[1].split(f"</{tag}>", 1)[0].strip()


ANALYSIS = {
    "audience_insight": "They want to know where their food comes from.", "key_messages": ["Fresh [F1]", "Family [F2]"],
    "angles": ["harvest", "family table"], "tone_guide_ar": "دافئ وبسيط", "tone_guide_en": "Warm and simple",
    "risks": ["health claims"], "missing_info": [],
    "visual_concepts": [{"title": "Table", "prompt": "A rustic wooden table with bread and a small bowl, soft morning light"},
                        {"title": "Grove", "prompt": "Rows of olive trees at sunrise, Zaytoun Valley hills in the distance"}],
}


def good_copy(system: str, user: str) -> dict:
    brief = json.loads(_between(user, "brief"))
    brand = json.loads(_between(user, "brand"))
    ar = "Write the Arabic copy" in system
    name = brand["name_ar"] if ar else brand["name"]
    phrase = next((p for p in brief["must_include"] if bool(re.search("[ء-ي]", p)) == ar), "")
    if ar:
        body = f"{phrase} من {name} وصل إلى مائدتكم. تفاصيل بسيطة تصنع الفرق في يومكم."
        return {"headlines": {"variants": [f"{name} معكم كل يوم", "حكاية تبدأ من الأرض", "بساطة تجمع العائلة"]},
                "description": {"short": f"{name} يصل إليكم مباشرة وببساطة.", "long": f"{name} خيار بسيط وواضح لكم. " * 4, "fact_ids": ["F1"]},
                "ctas": {"variants": ["اطلبوا الآن", "اكتشفوا المزيد", "تواصلوا معنا"]},
                "captions": [{"platform": p, "hook": f"مرحبا بكم مع {name}", "body": body, "cta": "اكتشفوا المزيد",
                              "hashtags": brand["required_hashtags"] + (["#طبيعة", "#عائلة"] if p != "x" else []),
                              "fact_ids": ["F1"]} for p in brief["platforms"]]}
    body = f"The {phrase} from {name} is here. Simple details that make your day easier."
    return {"headlines": {"variants": [f"{name}, every day", "A story from the ground up", "Simple things, shared"]},
            "description": {"short": f"{name} comes straight to you.", "long": f"{name} is a simple and clear choice. " * 4, "fact_ids": ["F1"]},
            "ctas": {"variants": ["Order now", "Learn more", "Talk to us"]},
            "captions": [{"platform": p, "hook": f"Meet {name}", "body": body, "cta": "Learn more",
                          "hashtags": brand["required_hashtags"] + (["#simple", "#family"] if p != "x" else []),
                          "fact_ids": ["F1"]} for p in brief["platforms"]]}


def good_plan(system: str, user: str) -> dict:
    brief = json.loads(_between(user, "brief"))
    langs = ["ar", "en"] if brief["language"] == "both" else [brief["language"]]
    days = []
    for d, p in re.findall(r"^day (\d): (\w+), role", _between(user, "calendar"), re.M):
        d = int(d)
        days.append({"day": d, "platform": p, "format": "video" if p == "tiktok" else "post", "slot": "evening", "goal": f"Goal {d}",
                     "visual_idea": "A close-up of the table", "fact_ids": ["F1"],
                     "ar": {"theme": f"فكرة اليوم {'أبجدهوز'[d - 1]}", "caption": "نشارككم تفاصيل يومنا ببساطة.", "hashtags": ["#بساطة"]} if "ar" in langs else None,
                     "en": {"theme": f"Theme {'abcdefg'[d - 1]}", "caption": "We share the details of our day.", "hashtags": ["#simple"]} if "en" in langs else None})
    return {"days": days}


def good_review(system: str, user: str) -> dict:
    keys = re.findall(r"^### (\S+)", _between(user, "content"), re.M)
    return {"reviews": [{"key": k, "scores": {"accuracy": 5, "relevance": 4, "brand_tone": 5, "format": 4}, "findings": []} for k in keys]}


def same_items(system: str, user: str) -> dict:
    items = json.loads(_between(user, "content"))
    return {"items": [{"key": i["key"], "body": i["body"]} for i in items]}


SEEN = {"product_type": "illustration of a bottle", "summary": "A dark green bottle.", "colors": ["green", "beige"],
        "materials": ["glass"], "shape": "bottle", "visible_text": ["ZAYTOUN", "500 ml"], "setting": "table", "uncertain": []}


class Models:
    """Scripted answers per prompt; tests override single entries: models.answers['write_copy'] = fn(system, user)."""

    def __init__(self):
        self.answers = {"extract_image_attributes": lambda s, u: SEEN, "analyse_brief": lambda s, u: ANALYSIS,
                        "write_copy": good_copy, "plan_week": good_plan, "review_content": good_review, "revise_items": same_items}
        self.log: list[tuple[str, str]] = []

        def handler(name):
            def run(system, user, schema_name):
                self.log.append((name, user))
                return self.answers[name](system, user)
            return run

        self.provider = MockProvider(provider_name="mock", model="mock", handlers={n: handler(n) for n in self.answers})
        self.providers = Providers(self.provider, self.provider, self.provider)

    def count(self, name: str) -> int:
        return sum(1 for n, _ in self.log if n == name)


@pytest.fixture
def models() -> Models:
    return Models()


@pytest.fixture
def pipeline(settings, models) -> Pipeline:
    return Pipeline(settings, models.providers)


def make_campaign(key: str = "olive-oil", simulate: str | None = None, reference: bytes | None = None, **changes) -> str:
    brief = CampaignBrief.model_validate({**SAMPLES[key], **changes})
    with db.SessionLocal() as s:
        c = Campaign(brand_id=brief.brand_id, title=brief.title, brief=brief.model_dump(mode="json"), simulate_failure=simulate)
        s.add(c)
        s.flush()
        if reference is not None:
            media = Path(get_settings().media_dir)
            media.mkdir(parents=True, exist_ok=True)
            asset_id = new_id()
            (media / f"{asset_id}.jpg").write_bytes(reference)
            s.add(Asset(id=asset_id, campaign_id=c.id, kind="reference", filename=f"{asset_id}.jpg", media_type="image/jpeg"))
        s.commit()
        return c.id


def get_brand(brand_id: str = "br-zaytoun") -> Brand:
    with db.SessionLocal() as s:
        return s.get(Brand, brand_id)
