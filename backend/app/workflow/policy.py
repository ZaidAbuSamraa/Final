"""Deterministic routing policy and draft grounding checks.

The model classifies and drafts; this module decides. Every rule is listed in POLICY_DOC (shown in
the dashboard) so a reviewer can see exactly why a message was escalated.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from ..config import Settings
from ..models import KBArticle
from ..schemas import ClassificationOutput
from ..textutil import detect_language, numbers_in

POLICY_DOC = [
    {"rule": "possible_prompt_injection", "when": "the message contains instruction-override text",
     "effect": "escalate; holding reply only"},
    {"rule": "sensitive:<reason>", "when": "legal threat, payment data, account security, safety hazard, abuse, "
     "press/regulator, data deletion, large refund/compensation", "effect": "escalate to the support lead; holding reply only"},
    {"rule": "low_confidence", "when": "classification confidence below MIN_CLASSIFICATION_CONFIDENCE",
     "effect": "escalate for human triage; holding reply only"},
    {"rule": "complaint", "when": "category = complaint", "effect": "escalate to the support lead (a team lead "
     "answers complaints, FAQ-COMP-01); the AI may suggest a reply"},
    {"rule": "needs_triage", "when": "category = other", "effect": "escalate; holding reply only"},
    {"rule": "no_knowledge", "when": "best knowledge coverage below MIN_KNOWLEDGE_SCORE",
     "effect": "escalate; holding reply only (the AI is not allowed to answer without a source)"},
    {"rule": "partnership", "when": "intent = partnership (reseller/distributor terms are a business decision)",
     "effect": "escalate to sales; the AI may suggest a reply"},
    {"rule": "model_requested_human", "when": "the drafting model set needs_human", "effect": "escalate"},
    {"rule": "draft_failed_grounding", "when": "the draft cites unknown articles, states numbers not in the cited "
     "articles or the message, promises refunds/compensation, asks for card data/passwords, or uses the wrong "
     "language", "effect": "escalate; the template reply is offered instead"},
    {"rule": "(none)", "when": "none of the above", "effect": "auto-draft, waits in the approval queue"},
]

ROLE_BY_CATEGORY = {"sales_lead": "sales", "product_inquiry": "sales", "complaint": "support_lead",
                    "support_request": "support", "other": "support_lead"}
BILLING_INTENTS = {"refund_request", "payment_issue"}
_HOLDING_REASONS = ("possible_prompt_injection", "sensitive:", "low_confidence", "needs_triage", "no_knowledge")


@dataclass
class RouteDecision:
    route: str  # auto_draft | escalated
    reasons: list[str] = field(default_factory=list)
    priority: str = "low"
    assignee_role: str = "support"
    draft_mode: str = "answer"  # answer | holding


def decide(c: ClassificationOutput, injection: list[str], top_coverage: float, settings: Settings) -> RouteDecision:
    reasons: list[str] = []
    if injection:
        reasons.append("possible_prompt_injection")
    reasons += [f"sensitive:{r}" for r in c.sensitive_reasons]
    if c.confidence < settings.min_classification_confidence:
        reasons.append("low_confidence")
    if c.category == "complaint":
        reasons.append("complaint")
    if c.category == "other":
        reasons.append("needs_triage")
    if c.intent == "partnership":
        reasons.append("partnership")
    if c.category != "other" and top_coverage < settings.min_knowledge_score:
        reasons.append("no_knowledge")

    high_flags = {"legal_threat", "safety_hazard", "account_security"}
    if c.urgency == "high" or high_flags & set(c.sensitive_reasons) or (
            c.category == "complaint" and c.sentiment == "negative" and c.urgency != "low"):
        priority = "high"
    elif c.urgency == "medium" or c.category == "complaint" or c.is_sensitive:
        priority = "medium"
    else:
        priority = "low"

    if c.is_sensitive or c.category == "complaint":
        role = "support_lead"
    elif c.intent in BILLING_INTENTS:
        role = "billing"
    else:
        role = ROLE_BY_CATEGORY[c.category]
    holding = any(r.startswith(_HOLDING_REASONS) for r in reasons)
    return RouteDecision("escalated" if reasons else "auto_draft", reasons, priority, role,
                         "holding" if holding else "answer")


# --------------------------------------------------------------------------- #
# Draft grounding
# --------------------------------------------------------------------------- #
_COMMITMENTS = re.compile(
    r"(refund|compensation|credit|reimbursement)\s+(has|have|was|were)\s+been\s+(approved|processed|issued|sent|granted)"
    r"|we\s+(will|'ll|are going to)\s+(refund|compensate|reimburse)|(you will|you'll)\s+(receive|get)\s+a\s+(full\s+)?refund"
    r"|\bguarantee(d)?\b|free of charge as (an )?exception"
    r"|تمت الموافقة على|تم (استرداد|ارجاع|إرجاع) (المبلغ|مبلغك)|سنقوم بتعويض|سنعوضك|سيتم تعويضك|نضمن لك|سنعيد لك المبلغ",
    re.IGNORECASE,
)
_ASKS_SECRETS = re.compile(
    r"(send|share|provide|give|confirm)\s+(us\s+|me\s+)?(your\s+)?(full\s+)?(card number|credit card|cvv|password|pin)"
    r"|(ارسل|أرسل|زودنا|ابعث|ابعتلنا)\s*(لنا\s+)?(ب)?(رقم البطاقة|رقم بطاقتك|كلمة المرور|كلمة السر|الرمز السري)",
    re.IGNORECASE,
)


def grounding_issues(reply: str, cited: list[str], retrieved_ids: list[str], articles: list[KBArticle],
                     customer_text: str, expected_language: str) -> list[str]:
    issues: list[str] = []
    for a in cited:
        if a not in retrieved_ids:
            issues.append(f"cites an article that was not retrieved: {a}")
    if not cited:
        issues.append("no knowledge article cited")
    def nums(a: KBArticle) -> set[float]:
        return numbers_in(a.body_en) | numbers_in(a.body_ar) | numbers_in(a.title_en)

    allowed: set[float] = set(numbers_in(customer_text))
    for a in articles:
        if a.id in cited:
            allowed |= nums(a)
    for n in sorted(numbers_in(reply)):
        if n <= 2 and float(n).is_integer():
            continue  # "1 business day", "2 options"... appear in articles anyway; too small to mislead
        if n not in allowed:
            source = next((a.id for a in articles if a.id not in cited and n in nums(a)), None)
            issues.append(f"number {n:g} comes from {source}, which the draft does not cite" if source
                          else f"number {n:g} is not in the cited articles or the customer message")
    if m := _COMMITMENTS.search(reply):
        issues.append(f"unauthorised commitment: '{m.group(0)[:60]}'")
    if m := _ASKS_SECRETS.search(reply):
        issues.append(f"asks for secret data: '{m.group(0)[:60]}'")
    lang = detect_language(reply)
    # A customer who mixes Arabic and English may be answered in either language.
    if expected_language in ("ar", "en") and detect_language(customer_text) != "mixed" \
            and lang not in (expected_language, "mixed"):
        issues.append(f"reply language {lang} does not match the customer's language {expected_language}")
    return issues


# --------------------------------------------------------------------------- #
# Templates (deterministic replies; always grounded)
# --------------------------------------------------------------------------- #
def holding_reply(language: str, business: str, complaint: bool) -> tuple[str, list[str]]:
    if complaint:
        if language == "ar":
            return (f"نعتذر عن تجربتك ونقدّر تواصلك معنا. تم تحويل رسالتك إلى قائد الفريق وسيتواصل معك خلال 24 ساعة.\n"
                    f"فريق دعم {business}", ["FAQ-COMP-01"])
        return (f"We are sorry about your experience and thank you for telling us. Your message has been passed to a "
                f"team lead, who will reply within 24 hours.\n{business} Support", ["FAQ-COMP-01"])
    if language == "ar":
        return (f"شكراً لتواصلك مع {business}. وصلتنا رسالتك وسيراجعها أحد أعضاء فريقنا ويرد عليك في أقرب وقت.\n"
                f"فريق دعم {business}", [])
    return (f"Thank you for contacting {business}. We have received your message and a member of our team will review "
            f"it and get back to you as soon as possible.\n{business} Support", [])


def template_answer(language: str, business: str, article: KBArticle) -> tuple[str, list[str]]:
    if language == "ar":
        return (f"شكراً لتواصلك معنا. إليك المعلومات المتعلقة بسؤالك:\n{article.body_ar}\nفريق دعم {business}",
                [article.id])
    return (f"Thank you for your message. Here is the information related to your question:\n{article.body_en}\n"
            f"{business} Support", [article.id])
