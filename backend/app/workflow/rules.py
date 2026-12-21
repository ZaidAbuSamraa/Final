"""Rule-based classifier used when the LLM is unavailable, plus deterministic safety checks
(sensitive data, safety words, prompt injection) that run on every message, LLM or not.

The fallback is intentionally conservative: when no keyword matches, confidence is low and the
router sends the message to a human instead of guessing.
"""
from __future__ import annotations

import re

from ..schemas import ClassificationOutput, Entities
from ..textutil import detect_language, normalize_arabic, normalize_digits

# (intent, category, keywords). Order matters: the first matching intent wins.
INTENT_RULES: list[tuple[str, str, tuple[str, ...]]] = [
    ("bulk_order", "sales_lead", ("bulk", "wholesale", "quote", "quotation", "units", "for our office", "for our hotel",
                                  "for our company", "reseller", "distributor", "invoice our company", "tax number", "جملة", "عرض سعر", "كمية", "وحدة",
                                  "لشركتنا", "للشركة", "للفندق", "لمكتبنا", "موزع", "مشروع")),
    ("partnership", "sales_lead", ("partnership", "partner with", "collaborat", "شراكة", "تعاون")),
    ("refund_request", "support_request", ("refund", "money back", "استرداد", "استرجاع المبلغ", "ارجاع الفلوس", "يرجعولي",
                                           "رجعولي مصاري", "بدي مصاري", "فلوسي")),
    ("payment_issue", "support_request", ("charged twice", "double charge", "payment failed", "deducted",
                                          "خصم مرتين", "انخصم", "انسحب المبلغ", "فشل الدفع", "الدفع ما زبط")),
    ("return_exchange", "support_request", ("return", "exchange", "send it back", "wrong item", "ارجاع", "استبدال",
                                            "تبديل", "بدي ارجع", "غلط")),
    ("warranty_claim", "support_request", ("warranty", "guarantee", "ضمان", "كفالة")),
    ("order_status", "support_request", ("where is my order", "order status", "tracking", "track my", "not arrived",
                                         "hasn't arrived", "has not arrived", "still waiting", "is late", "arrived late", "delayed",
                                         "وين الطلب", "وين طلبي", "تتبع", "ما وصل", "لم يصل", "متاخر", "تاخر",
                                         "حالة الطلب")),
    ("account_access", "support_request", ("password", "login", "log in", "logged into", "my account", "sign in", "account locked", "كلمة المرور",
                                           "كلمة السر", "باسورد", "تسجيل الدخول", "حسابي")),
    ("technical_issue", "support_request", ("not working", "doesn't work", "does not work", "won't connect",
                                            "not connecting", "offline", "keeps disconnecting", "error", "stopped",
                                            "broken", "defective", "ما بيشتغل", "لا يعمل", "ما يشتغل", "خربان",
                                            "معطل", "ما بيشبك", "لا يتصل", "مش شغال", "عطل")),
    ("pricing", "product_inquiry", ("price", "how much", "cost", "discount", "offer", "سعر", "بكم", "كم سعر",
                                    "قديش", "كم ثمن", "بيكلف", "تكلفة", "خصم", "عرض")),
    ("availability", "product_inquiry", ("in stock", "available", "availability", "restock", "do you have", "do you sell",
                                         "عندكم", "هل يوجد", "متوفر", "متوفره",
                                         "موجود", "متى يتوفر")),
    ("product_question", "product_inquiry", ("does it", "compatible", "work with", "supports", "does it support", "specs", "specification", "feature",
                                             "difference between", "do i need", "what does", "هل يعمل", "يدعم", "متوافق", "مواصفات", "الفرق", "تنفع",
                                             "بتتحمل", "يتحمل")),
    ("feedback", "other", ("great service", "thank you for", "love the", "شكرا على", "خدمة ممتازة")),
]
BUY_WORDS = ("buy", "purchase", "place an order", "want to order", "i want to get", "interested in buying", "اشتري", "شراء", "بدي اطلب",
             "حاب اشتري", "بدنا نشتري", "نشتري", "اطلب")
COMPLAINT_WORDS = ("complaint", "complain", "unacceptable", "terrible", "worst", "disappointed", "angry", "scam",
                   "never again", "ridiculous", "awful", "horrible", "speak to a manager", "شكوى", "مش مقبول", "غير مقبول",
                   "سيئ", "سيئة", "زفت", "اسوا", "حرامي", "نصب", "زعلان", "مستاء", "ما بعرف شو هالخدمة", "خدمة سيئة",
                   "المدير")
NEGATIVE_WORDS = COMPLAINT_WORDS + ("problem", "issue", "still", "again", "frustrat", "مشكلة", "للاسف", "للأسف",
                                    "ما زال", "لسا", "مرة ثانية")
POSITIVE_WORDS = ("thanks", "thank you", "great", "love", "excellent", "happy", "شكرا", "ممتاز", "رائع", "حلو")
URGENT_WORDS = ("urgent", "asap", "immediately", "today", "right now", "emergency", "ضروري", "عاجل", "فورا",
                "اليوم", "حالا", "مستعجل")

SENSITIVE_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("legal_threat", re.compile(r"lawyer|attorney|\bsue\b|\bcourt\b|legal action|محامي|محكمه|محكمة|قضيه|قضية|اشتكي عليكم|"
                                r"رفع دعوى", re.I)),
    ("personal_or_payment_data", re.compile(r"\b(?:\d[ -]?){13,19}\b|cvv|\bpin\b|my password is|كلمة السر هي|"
                                            r"رقم البطاقة", re.I)),
    ("account_security", re.compile(r"hacked|someone (else )?(logged|accessed)|unauthori[sz]ed|اختراق|انسرق الحساب|"
                                    r"حدا فات على حسابي|تم اختراق", re.I)),
    ("safety_hazard", re.compile(r"\bfire\b|smoke|\bburn(ed|t|ing)?\b|\bsparks?\b|electric shock|\bmelt(ed|ing)\b|"
                                 r"حريق|دخان|احترق|شرار|كهربني|صعقه|صعقة|ذاب", re.I)),
    ("abusive_language", re.compile(r"\bidiot|\bstupid\b|\bthie(f|ves)\b|حراميه|حرامية|نصابين|حيوان|غبي", re.I)),
    ("media_or_regulator", re.compile(r"social media|journalist|\bpress\b|consumer protection|regulator|post (it|this) "
                                      r"(on|everywhere)|حماية المستهلك|الصحافه|الصحافة|بنشر|سوشال ميديا|فيسبوك", re.I)),
    ("data_deletion_request", re.compile(r"delete (all )?my (data|account|information)|remove my data|"
                                         r"احذفوا بياناتي|حذف بياناتي|امسحوا بياناتي", re.I)),
    ("large_refund_or_compensation", re.compile(r"compensat|reimburse me for|تعويض", re.I)),
]
_ORDER_ID = re.compile(r"\bST[-\s]?(\d{4,6})\b", re.I)
# A count followed (within two words) by a product/unit noun: "60 Smart Locks", "three of the 3-packs" is not
# matched on purpose (ambiguous), "12 كاميرا", "15 موظف" is not a product.
_QUANTITY = re.compile(r"\b(\d{1,6})\s*(?:x\s*)?(?:[a-z\u0621-\u064A-]+\s+){0,2}?(units?|pcs|pieces|devices|"
                       r"cameras?|locks?|plugs?|bulbs?|thermostats?|hubs?|doorbells?|packs?|routers?|"
                       r"وحدة|وحدات|قطعة|قطع|جهاز|اجهزة|كاميرا|كاميرات|قفل|اقفال|لمبة|لمبات|قابس)\b", re.I)
PRODUCT_TERMS = {
    "Smart Plug": ("plug", "socket", "قابس", "فيشة", "بلج"), "Smart Bulb": ("bulb", "lamp", "لمبة", "مصباح"),
    "Security Camera Pro": ("camera", "cctv", "كاميرا", "كاميرات"), "Video Doorbell": ("doorbell", "جرس"),
    "Smart Thermostat": ("thermostat", "ثرموستات"), "Home Hub": ("hub", "zigbee", "هب"),
    "Mesh Wi-Fi": ("mesh", "router", "راوتر", "ميش"), "Smart Lock": ("lock", "قفل", "اقفال"),
}


def _norm(text: str) -> str:
    return normalize_arabic(normalize_digits(text.lower()))


_AR = "\u0621-\u064A"
_PATTERNS: dict[str, re.Pattern[str]] = {}


def _pattern(word: str) -> re.Pattern[str]:
    """Whole-word match. Arabic words may carry a clitic prefix (و، ف، ب، ل، ال); English keywords
    match at a word start so stems like "frustrat" or "compensat" still work."""
    if word not in _PATTERNS:
        w = re.escape(_norm(word))
        if re.search(f"[{_AR}]", word):
            _PATTERNS[word] = re.compile(f"(?<![{_AR}])(?:و|ف|ب|ل|وال|بال|ال)?{w}(?![{_AR}])")
        else:
            _PATTERNS[word] = re.compile(f"(?<![a-z]){w}")
    return _PATTERNS[word]


def _has(text: str, words: tuple[str, ...]) -> list[str]:
    return [w for w in words if _pattern(w).search(text)]


def sensitive_flags(text: str) -> list[str]:
    t = _norm(text)
    return [name for name, pattern in SENSITIVE_PATTERNS if pattern.search(t) or pattern.search(text)]


def extract_entities(text: str) -> Entities:
    t = _norm(text)
    order = _ORDER_ID.search(text)
    qty = _QUANTITY.search(t)
    products = [name for name, terms in PRODUCT_TERMS.items() if _has(t, terms)]
    return Entities(products=products, order_id=f"ST-{order.group(1)}"
                    if order else None, quantity=int(qty.group(1)) if qty else None)


def classify_rules(text: str) -> ClassificationOutput:
    t = _norm(text)
    intent, category, hits = "other", "other", 0
    for it, cat, words in INTENT_RULES:
        found = _has(t, words)
        if found:
            intent, category, hits = it, cat, len(found)
            break
    buy = _has(t, BUY_WORDS)
    complaint = _has(t, COMPLAINT_WORDS)
    if buy and category in ("product_inquiry", "other"):
        category, hits = "sales_lead", hits + len(buy)
        intent = intent if intent != "other" else "pricing"
    entities = extract_entities(text)
    if (entities.quantity or 0) >= 10 and category in ("product_inquiry", "other", "sales_lead"):
        category, intent, hits = "sales_lead", "bulk_order", hits + 1
    flags = sensitive_flags(text)
    if complaint or ({"safety_hazard", "legal_threat"} & set(flags) and category == "other"):
        category, hits = "complaint", hits + len(complaint) + 1
        if intent in ("other", "feedback"):
            intent = "feedback"
    negative = _has(t, NEGATIVE_WORDS)
    positive = _has(t, POSITIVE_WORDS)
    sentiment = "negative" if negative or complaint else ("positive" if positive else "neutral")
    urgent = _has(t, URGENT_WORDS)
    if flags and any(f in ("safety_hazard", "legal_threat", "account_security") for f in flags):
        urgency = "high"
    elif complaint and (urgent or len(complaint) >= 2):
        urgency = "high"
    elif urgent or intent in ("technical_issue", "order_status", "payment_issue") or complaint:
        urgency = "medium"
    else:
        urgency = "low"
    confidence = 0.3 if category == "other" else min(0.85, 0.55 + 0.1 * hits)
    queries = [intent.replace("_", " ")] + [p.lower() for p in entities.products[:2]]
    return ClassificationOutput(
        language=detect_language(text), category=category, intent=intent, sentiment=sentiment, urgency=urgency,
        confidence=round(confidence, 2), is_sensitive=bool(flags), sensitive_reasons=flags, entities=entities,
        search_queries=queries if category != "other" else [],
        summary=f"Rule-based: {category} / {intent} (keywords matched: {hits}).",
    )
