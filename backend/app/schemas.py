"""Request/response contracts: the campaign brief, the JSON each model call must return, and API bodies."""
from __future__ import annotations

import re
from typing import Annotated, Any, Literal

from pydantic import (BaseModel, BeforeValidator, ConfigDict, Field, HttpUrl, ValidationInfo, field_validator,
                      model_validator)

from .platforms import PLATFORMS, clean_hashtag

Lang = Literal["ar", "en"]
PlatformKey = Literal["instagram", "facebook", "x", "linkedin", "tiktok"]
TONES = ("warm", "professional", "playful", "premium", "bold", "educational", "inspiring")
OBJECTIVES = ("awareness", "launch", "engagement", "leads", "sales", "retention")
STAGES = ("vision", "analysis", "copy", "plan", "review", "revision", "visual")
CHECKLIST = {
    "accuracy": "Every number, price, date and claim comes from the brief's facts; nothing is invented or exaggerated.",
    "relevance": "Speaks to the campaign's audience and objective, names the brand or product, includes required phrases.",
    "brand_tone": "Follows the brand voice and the requested tone; no banned terms.",
    "format": "Fits the platform (length, hashtags), is complete, in the right language, and the Arabic reads naturally.",
}
ChecklistKey = Literal["accuracy", "relevance", "brand_tone", "format"]


# Models like typographic characters that break copy-paste, search and our checks: non-breaking hyphens and spaces.
_TYPOGRAPHY = str.maketrans({"\u2010": "-", "\u2011": "-", "\u00a0": " ", "\u202f": " ", "\u200b": None})


def _strip(v: Any) -> Any:
    return v.translate(_TYPOGRAPHY).strip() if isinstance(v, str) else v


def _clean_list(v: Any) -> Any:
    return [s.strip() for s in v if not isinstance(s, str) or s.strip()] if isinstance(v, list) else v


Text = Annotated[str, BeforeValidator(_strip)]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


# --------------------------------------------------------------------------- #
# Campaign brief
# --------------------------------------------------------------------------- #
class CampaignBrief(Strict):
    """What the marketing team fills in. `facts` is the only source of product claims."""
    title: Annotated[Text, Field(min_length=3, max_length=160)]
    brand_id: Annotated[str, Field(min_length=1, max_length=32)]
    product_name: Annotated[Text, Field(min_length=2, max_length=120)]
    product_name_ar: Annotated[Text, Field(max_length=120)] = ""
    product_type: Literal["product", "service"] = "product"
    description: Annotated[Text, Field(min_length=20, max_length=1200)]
    facts: Annotated[list[Annotated[str, Field(min_length=3, max_length=240)]], BeforeValidator(_clean_list),
                     Field(min_length=2, max_length=12)]
    offer: Annotated[Text, Field(max_length=240)] = ""
    audience: Annotated[Text, Field(min_length=5, max_length=400)]
    objectives: Annotated[list[Literal[OBJECTIVES]], Field(min_length=1, max_length=3)]
    tone: Literal[TONES] = "warm"
    language: Literal["ar", "en", "both"] = "both"
    platforms: Annotated[list[PlatformKey], Field(min_length=1, max_length=3)]
    constraints: Annotated[list[Annotated[str, Field(max_length=240)]], BeforeValidator(_clean_list),
                           Field(max_length=10)] = []
    must_include: Annotated[list[Annotated[str, Field(max_length=80)]], BeforeValidator(_clean_list),
                            Field(max_length=5)] = []
    link: HttpUrl | None = None

    @field_validator("objectives", "platforms")
    @classmethod
    def unique(cls, v: list[str]) -> list[str]:
        return list(dict.fromkeys(v))

    @property
    def languages(self) -> list[str]:
        return ["ar", "en"] if self.language == "both" else [self.language]

    @property
    def fact_list(self) -> dict[str, str]:
        """Facts with stable IDs the model must cite: F1..Fn, plus OFFER."""
        out = {f"F{i}": f for i, f in enumerate(self.facts, 1)}
        if self.offer:
            out["OFFER"] = self.offer
        return out


# --------------------------------------------------------------------------- #
# Model outputs (editable structured JSON)
# --------------------------------------------------------------------------- #
class ImageAttributes(Strict):
    """What the vision model can see. It is told not to infer anything that is not visible."""
    product_type: str
    summary: str
    colors: list[str]
    materials: list[str]
    shape: str
    visible_text: list[str]
    setting: str
    uncertain: list[str]


class VisualConcept(Strict):
    title: Annotated[Text, Field(min_length=2, max_length=120)]
    prompt: Annotated[Text, Field(min_length=20, max_length=700)]


class BriefAnalysis(Strict):
    audience_insight: Text
    key_messages: Annotated[list[Text], Field(min_length=2, max_length=5)]
    angles: Annotated[list[Text], Field(min_length=2, max_length=5)]
    tone_guide_ar: Text
    tone_guide_en: Text
    risks: list[Text]
    missing_info: list[Text]
    visual_concepts: Annotated[list[VisualConcept], Field(min_length=1, max_length=3)]


Hashtags = Annotated[list[str], Field(max_length=12)]


_TRAILING_TAGS = re.compile(r"(?:\s*#\w+)+\s*$")


def _move_trailing_tags(data: Any, text_field: str) -> Any:
    """Models sometimes also end the text with the hashtags. They belong in `hashtags`, or they are printed twice."""
    if isinstance(data, dict) and isinstance(data.get(text_field), str) and isinstance(data.get("hashtags"), list):
        if m := _TRAILING_TAGS.search(data[text_field]):
            return {**data, text_field: data[text_field][:m.start()].rstrip(), "hashtags": data["hashtags"] + m.group(0).split()}
    return data


def _tags(v: list[str]) -> list[str]:
    return list(dict.fromkeys(t for t in (clean_hashtag(x) for x in v) if t))


class HeadlinesBody(Strict):
    variants: Annotated[list[Annotated[Text, Field(min_length=3, max_length=120)]], Field(min_length=3, max_length=5)]


class DescriptionBody(Strict):
    short: Annotated[Text, Field(min_length=20, max_length=300)]
    long: Annotated[Text, Field(min_length=60, max_length=1500)]
    fact_ids: list[str]


class CtasBody(Strict):
    variants: Annotated[list[Annotated[Text, Field(min_length=2, max_length=60)]], Field(min_length=3, max_length=5)]


class CaptionBody(Strict):
    hook: Annotated[Text, Field(min_length=3, max_length=200)]
    body: Annotated[Text, Field(max_length=2000)]
    cta: Annotated[Text, Field(max_length=200)]
    hashtags: Hashtags
    fact_ids: list[str]

    _norm = field_validator("hashtags")(_tags)

    @model_validator(mode="before")
    @classmethod
    def tidy(cls, data: Any) -> Any:
        return _move_trailing_tags(_move_trailing_tags(data, "cta"), "body")


class PlanText(Strict):
    theme: Annotated[Text, Field(min_length=2, max_length=120)]
    caption: Annotated[Text, Field(min_length=10, max_length=600)]
    hashtags: Hashtags

    _norm = field_validator("hashtags")(_tags)

    @model_validator(mode="before")
    @classmethod
    def tidy(cls, data: Any) -> Any:
        return _move_trailing_tags(data, "caption")


class PlanDayBody(Strict):
    day: Annotated[int, Field(ge=1, le=7)]
    platform: PlatformKey
    format: Annotated[Text, Field(min_length=2, max_length=20)]
    slot: Literal["morning", "midday", "evening"]
    goal: Annotated[Text, Field(min_length=3, max_length=160)]
    visual_idea: Annotated[Text, Field(min_length=5, max_length=300)]
    fact_ids: list[str]
    ar: PlanText | None = None
    en: PlanText | None = None

    @field_validator("format")
    @classmethod
    def known_format(cls, v: str, info: ValidationInfo) -> str:
        platform = info.data.get("platform")
        if platform and v.lower() not in PLATFORMS[platform].formats:
            raise ValueError(f"format for {platform} must be one of {', '.join(PLATFORMS[platform].formats)}")
        return v.lower()

    @model_validator(mode="after")
    def requested_languages(self, info: ValidationInfo):
        wanted = (info.context or {}).get("languages") or []
        missing = [lang for lang in wanted if getattr(self, lang) is None]
        if missing or not (self.ar or self.en):
            raise ValueError(f"text missing for: {', '.join(missing) or 'ar/en'}")
        return self


BODY_MODELS: dict[str, type[Strict]] = {"headlines": HeadlinesBody, "description": DescriptionBody, "ctas": CtasBody,
                                       "caption": CaptionBody, "plan_day": PlanDayBody}


class PlatformCaption(CaptionBody):
    platform: PlatformKey


class CopyOutput(Strict):
    headlines: HeadlinesBody
    description: DescriptionBody
    ctas: CtasBody
    captions: list[PlatformCaption]

    @model_validator(mode="after")
    def all_platforms(self, info: ValidationInfo):
        wanted = (info.context or {}).get("platforms")
        got = [c.platform for c in self.captions]
        if wanted and sorted(got) != sorted(wanted):
            raise ValueError(f"need exactly one caption for each of: {', '.join(wanted)} (got: {', '.join(got)})")
        return self


WEEK = ("introduce", "explain how it is made or works", "show the product or service in use", "engage with a question",
        "prove one point with facts", "present the offer or the price", "close with a clear invitation")


class PlanOutput(Strict):
    """A part of the week. The calendar (which day goes to which platform) is decided in code and passed as context."""

    days: list[PlanDayBody]

    @model_validator(mode="after")
    def follows_the_calendar(self, info: ValidationInfo):
        wanted: dict[int, str] = (info.context or {}).get("calendar") or {}
        if {d.day: d.platform for d in self.days} != wanted or len(self.days) != len(wanted):
            raise ValueError("return exactly these days: " + ", ".join(f"day {d} on {p}" for d, p in wanted.items()))
        return self


class ReviewScores(Strict):
    accuracy: Annotated[int, Field(ge=1, le=5)]
    relevance: Annotated[int, Field(ge=1, le=5)]
    brand_tone: Annotated[int, Field(ge=1, le=5)]
    format: Annotated[int, Field(ge=1, le=5)]


class ReviewFinding(Strict):
    checklist: ChecklistKey
    quote: str
    problem: str
    suggestion: str


class ItemReview(Strict):
    key: str
    scores: ReviewScores
    findings: list[ReviewFinding]


class ReviewOutput(Strict):
    reviews: list[ItemReview]


class RevisedItem(Strict):
    key: str
    body: dict[str, Any]  # validated against BODY_MODELS[kind] when it is applied


class RevisionOutput(Strict):
    items: list[RevisedItem]


# --------------------------------------------------------------------------- #
# API request bodies
# --------------------------------------------------------------------------- #
Reviewer = Annotated[Text, Field(min_length=2, max_length=80)]
Color = Annotated[str, Field(pattern=r"^#[0-9a-fA-F]{6}$")]


class BrandColors(Strict):
    primary: Color
    accent: Color
    background: Color
    text: Color


ShortList = Annotated[list[Annotated[str, Field(max_length=200)]], BeforeValidator(_clean_list), Field(max_length=12)]


class BrandIn(Strict):
    name: Annotated[Text, Field(min_length=2, max_length=80)]
    name_ar: Annotated[Text, Field(min_length=2, max_length=80)]
    description: Annotated[Text, Field(max_length=600)] = ""
    voice: Annotated[Text, Field(max_length=600)] = ""
    dos: ShortList = []
    donts: ShortList = []
    banned_terms: ShortList = []
    required_hashtags: Annotated[list[str], Field(max_length=4)] = []
    colors: BrandColors

    _norm = field_validator("required_hashtags")(_tags)


class CampaignCreate(Strict):
    brief: CampaignBrief
    reviewer: Reviewer
    reference_asset_ids: Annotated[list[Annotated[str, Field(pattern=r"^[a-f0-9]{16}$")]], Field(max_length=3)] = []
    simulate_failure: Literal["vision", "analysis", "copy", "plan", "review", "visual"] | None = None


class ReviewerOnly(Strict):
    reviewer: Reviewer


class ItemEdit(Strict):
    reviewer: Reviewer
    body: dict[str, Any]


class ItemRegenerate(Strict):
    reviewer: Reviewer
    instruction: Annotated[Text, Field(max_length=400)] = ""


class ItemRestore(Strict):
    reviewer: Reviewer
    version: Annotated[int, Field(ge=1)]


class HumanChecklist(Strict):
    accuracy: bool
    relevance: bool
    brand_tone: bool
    format: bool


class ItemApprove(Strict):
    reviewer: Reviewer
    checklist: HumanChecklist
    override_note: Annotated[Text, Field(max_length=400)] = ""


class ItemReject(Strict):
    reviewer: Reviewer
    note: Annotated[Text, Field(min_length=3, max_length=400)]


class VisualRequest(Strict):
    reviewer: Reviewer
    concept_index: Annotated[int, Field(ge=0, le=2)] = 0
    prompt: Annotated[Text, Field(max_length=700)] = ""  # overrides the concept's prompt
    platform: PlatformKey


class CreativeRequest(Strict):
    reviewer: Reviewer
    language: Lang
    platform: PlatformKey
    background_asset_id: Annotated[str, Field(pattern=r"^[a-f0-9]{16}$")] | None = None


class AssetReview(Strict):
    reviewer: Reviewer
    decision: Literal["approved", "rejected"]
