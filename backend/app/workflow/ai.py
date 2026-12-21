"""LLM classification and reply drafting, each with a deterministic fallback."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from ..config import Settings
from ..llm import CallRecorder, LLMError, LLMProvider, call_structured
from ..models import KBArticle
from ..prompts import CLASSIFY_PROMPT, DRAFT_PROMPT
from ..schemas import ClassificationOutput, DraftOutput
from ..textutil import detect_injection
from .rules import classify_rules, extract_entities, sensitive_flags


@dataclass
class ClassifyResult:
    output: ClassificationOutput
    generated_by: str  # llm | rules
    injection: list[str] = field(default_factory=list)
    llm_error: str | None = None
    safety_net: list[str] = field(default_factory=list)  # what the deterministic checks added


def _history_text(history: list[dict[str, Any]]) -> str:
    lines = [f"[{h['direction']}] {h['body'][:400]}" for h in history[-4:]]
    return "\n".join(lines) if lines else "(no earlier messages)"


async def classify(provider: LLMProvider | None, settings: Settings, text: str, channel: str,
                   history: list[dict[str, Any]], recorder: CallRecorder, *, fail: bool = False) -> ClassifyResult:
    injection = detect_injection(text)
    llm_error = None
    out: ClassificationOutput | None = None
    if provider is not None and provider.configured:
        try:
            out = await call_structured(
                provider, CLASSIFY_PROMPT,
                {"business": settings.business_name, "security": _security(), "channel": channel,
                 "history": _history_text(history), "message": text},
                ClassificationOutput, purpose="classify", recorder=recorder, max_tokens=1200, fail=fail,
            )
        except LLMError as exc:
            llm_error = str(exc)
    else:
        llm_error = "LLM provider not configured"
    generated_by = "llm" if out is not None else "rules"
    if out is None:
        out = classify_rules(text)

    # Deterministic safety net on top of the model: sensitive patterns and entities found by
    # regex are added even if the model missed them (it never removes what the model found).
    added: list[str] = []
    flags = sensitive_flags(text)
    for f in flags:
        if f not in out.sensitive_reasons:
            out.sensitive_reasons.append(f)
            added.append(f"sensitive:{f}")
    if out.sensitive_reasons and not out.is_sensitive:
        out.is_sensitive = True
    if "safety_hazard" in flags and out.urgency != "high":
        out.urgency = "high"
        added.append("urgency:high (safety words)")
    regex_entities = extract_entities(text)
    if regex_entities.order_id and not out.entities.order_id:
        out.entities.order_id = regex_entities.order_id
        added.append("entities.order_id")
    if regex_entities.quantity and not out.entities.quantity:
        out.entities.quantity = regex_entities.quantity
        added.append("entities.quantity")
    if regex_entities.products and not out.entities.products:
        out.entities.products = regex_entities.products
        added.append("entities.products")
    return ClassifyResult(out, generated_by, injection, llm_error, added)


@dataclass
class DraftResult:
    output: DraftOutput | None
    llm_error: str | None = None


def knowledge_block(articles: list[KBArticle], language: str) -> str:
    parts = []
    for a in articles:
        title = a.title_ar if language == "ar" else a.title_en
        body = a.body_ar if language == "ar" else a.body_en
        parts.append(f"[{a.id}] {title}\n{body}")
    return "\n\n".join(parts) if parts else "(no relevant articles)"


async def draft_reply(provider: LLMProvider | None, settings: Settings, text: str, history: list[dict[str, Any]],
                      classification: ClassificationOutput, articles: list[KBArticle], recorder: CallRecorder,
                      *, fail: bool = False) -> DraftResult:
    if provider is None or not provider.configured:
        return DraftResult(None, "LLM provider not configured")
    language = "ar" if classification.language == "ar" else "en"
    try:
        out = await call_structured(
            provider, DRAFT_PROMPT,
            {"business": settings.business_name, "security": _security(),
             "language_name": "Arabic" if language == "ar" else "English",
             "classification": json.dumps({k: classification.model_dump()[k] for k in
                                           ("category", "intent", "sentiment", "urgency")}),
             "history": _history_text(history), "message": text, "knowledge": knowledge_block(articles, language)},
            DraftOutput, purpose="draft", recorder=recorder, max_tokens=1500, fail=fail,
        )
        return DraftResult(out)
    except LLMError as exc:
        return DraftResult(None, str(exc))


def _security() -> str:
    from ..prompts import _SECURITY_NOTE
    return _SECURITY_NOTE
