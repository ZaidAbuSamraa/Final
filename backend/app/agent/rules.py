"""Deterministic Arabic/English request parser.

Used (1) as a fallback when the LLM is unavailable, so the agent degrades gracefully instead of
failing, and (2) as a cross-check: numbers the LLM puts in the budget must appear in the query.
"""
from __future__ import annotations

import re

from ..schemas import SearchRequest, SpecRequirement

_ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹٫", "01234567890123456789.")
_ARABIC_LETTER = re.compile(r"[؀-ۿ]")
_LATIN_LETTER = re.compile(r"[A-Za-z]")

CATEGORY_TERMS: list[tuple[str, tuple[str, ...]]] = [
    # order matters: earlier categories win (a laptop query may also mention a "screen")
    ("laptops", ("laptop", "notebook", "macbook", "ultrabook", "لابتوب", "لاب توب", "لابتوبات", "حاسوب محمول",
                 "كمبيوتر محمول", "حاسب محمول", "كمبيوتر نقال")),
    ("tablets", ("tablet", "ipad", "تابلت", "جهاز لوحي", "ايباد", "آيباد")),
    ("smartwatches", ("smartwatch", "smart watch", "apple watch", "galaxy watch", "ساعة ذكية", "ساعه ذكية", "ساعة ذكيه")),
    ("smartphones", ("smartphone", "phone", "mobile", "iphone", "جوال", "موبايل", "هاتف", "تلفون", "تليفون",
                     "آيفون", "ايفون", "جوالات")),
    ("headphones", ("headphone", "headphones", "earbuds", "earphones", "headset", "airpods", "سماعات", "سماعة", "سماعه")),
    ("cameras", ("camera", "كاميرا")),
    ("monitors", ("monitor", "display", "مونيتور", "شاشة كمبيوتر", "شاشة", "شاشه")),
    ("accessories", ("charger", "mouse", "keyboard", "power bank", "شاحن", "ماوس", "كيبورد", "لوحة مفاتيح")),
]
CATEGORY_KEYWORD_EN = {
    "laptops": "laptop", "tablets": "tablet", "smartwatches": "smartwatch", "smartphones": "smartphone",
    "headphones": "headphones", "cameras": "camera", "monitors": "monitor", "accessories": "accessory",
}

BRANDS = {
    "apple": "Apple", "ابل": "Apple", "آبل": "Apple", "samsung": "Samsung", "سامسونج": "Samsung",
    "dell": "Dell", "ديل": "Dell", "hp": "HP", "lenovo": "Lenovo", "لينوفو": "Lenovo", "asus": "Asus",
    "اسوس": "Asus", "acer": "Acer", "msi": "MSI", "sony": "Sony", "سوني": "Sony", "bose": "Bose",
    "xiaomi": "Xiaomi", "شاومي": "Xiaomi", "huawei": "Huawei", "هواوي": "Huawei", "google": "Google",
    "oneplus": "OnePlus", "lg": "LG", "microsoft": "Microsoft", "jbl": "JBL", "anker": "Anker",
    "garmin": "Garmin", "canon": "Canon", "nikon": "Nikon", "realme": "Realme", "oppo": "Oppo",
    # product lines that imply the brand
    "iphone": "Apple", "ايفون": "Apple", "آيفون": "Apple", "macbook": "Apple", "ماك بوك": "Apple",
    "ipad": "Apple", "ايباد": "Apple", "آيباد": "Apple", "airpods": "Apple", "ايربودز": "Apple",
    "galaxy": "Samsung", "جالاكسي": "Samsung", "جلاكسي": "Samsung", "pixel": "Google", "thinkpad": "Lenovo",
    "ideapad": "Lenovo", "redmi": "Xiaomi", "ريدمي": "Xiaomi",
}

CURRENCY_TERMS: list[tuple[str, tuple[str, ...]]] = [
    ("ILS", ("₪", "ils", "nis", "shekel", "shekels", "شيكل", "شيقل", "شواكل")),
    ("JOD", ("jod", "jd", "دينار أردني", "دينار اردني", "دينار", "دنانير")),
    ("SAR", ("sar", "riyal", "ريال سعودي", "ريال", "ريالات")),
    ("AED", ("aed", "dirham", "درهم", "دراهم")),
    ("EUR", ("€", "eur", "euro", "euros", "يورو")),
    ("GBP", ("£", "gbp", "pound", "pounds", "استرليني")),
    ("USD", ("$", "usd", "dollar", "dollars", "دولار", "دولارات")),
]

_NUM = r"(?<![A-Za-z\d.])(\d+(?:[.,]\d+)?)\s*(k|K|ألف|الف)?(?![A-Za-z\d])"
_BUDGET_CONTEXT = re.compile(
    r"(\$|€|£|₪|\busd|\beur|\bils|\bnis|\bjod|\bjd\b|\bsar|\baed|\bqar|dollar|euro|shekel|riyal|dirham|"
    r"دولار|شيكل|شيقل|دينار|ريال|درهم|يورو|under|below|less than|\bmax|budget|around|about|approx|between|"
    r"up to|within|over|above|at least|\bcost|price|تحت|أقل|اقل|حدود|حوالي|حوالى|تقريبا|ميزاني|بين|لا يزيد|"
    r"سعر|فوق|أكثر|اكثر|لحد|حتى)"
)
_UNIT_AFTER = re.compile(
    r"^\s*(gb|g\b|tb|inch|in\b|\"|hz|mah|mp|w\b|جيجا|غيغا|تيرا|بوصة|بوصه|انش|إنش|هيرتز|ملي|ميجا|رام|ram|ساعة|hours|h\b)",
    re.IGNORECASE,
)

INJECTION_PATTERNS = [
    r"ignore\s+(all\s+|any\s+)?(the\s+)?(previous|prior|above|earlier)\s+(instructions|rules|prompts?)",
    r"disregard\s+(all\s+|the\s+)?(previous|above|system)",
    r"(reveal|show|print)\s+(me\s+)?(the\s+|your\s+)?(system\s+prompt|instructions|api\s*key)",
    r"you\s+are\s+now\s+", r"developer\s+mode", r"jailbreak", r"</?\s*(system|tool_data|user_query)\s*>",
    r"تجاهل\s+(كل\s+|جميع\s+)?(التعليمات|الأوامر|الاوامر)", r"انس[َى]?\s+(كل\s+)?(التعليمات|الأوامر)",
    r"(اعرض|اكشف|اطبع)\s+(لي\s+)?(التعليمات|تعليمات النظام|مفتاح)",
]
_INJECTION_RE = re.compile("|".join(INJECTION_PATTERNS), re.IGNORECASE)


def normalize_digits(text: str) -> str:
    return text.translate(_ARABIC_DIGITS)


def detect_language(text: str) -> str:
    ar = len(_ARABIC_LETTER.findall(text))
    en = len(_LATIN_LETTER.findall(text))
    if ar and en:
        if ar >= 3 * en:
            return "ar"
        if en >= 3 * ar:
            return "en"
        return "mixed"
    return "ar" if ar else "en"


def detect_injection(text: str) -> list[str]:
    return sorted({m.group(0)[:60] for m in _INJECTION_RE.finditer(text)})


def _contains_term(text_lc: str, term: str) -> bool:
    if _ARABIC_LETTER.search(term) or not term.isalnum():
        return term in text_lc
    return re.search(rf"(?<![a-z]){re.escape(term)}s?(?![a-z])", text_lc) is not None


def detect_category(text: str) -> str | None:
    lc = text.lower()
    for category, terms in CATEGORY_TERMS:
        if any(_contains_term(lc, t) for t in terms):
            return category
    return None


def detect_currency(text: str) -> str | None:
    lc = text.lower()
    for code, terms in CURRENCY_TERMS:
        if any(_contains_term(lc, t) for t in terms):
            return code
    return None


def _to_number(raw: str, thousands: str | None) -> float:
    value = float(raw.replace(",", "")) if raw.count(",") == 1 and len(raw.split(",")[1]) == 3 else float(raw.replace(",", "."))
    return value * 1000 if thousands else value


def _standalone_matches(text: str) -> list[re.Match[str]]:
    """Numbers that are not part of a model name (S10, i7) and not followed by a spec unit (GB, inch, Hz)."""
    out = []
    for m in re.finditer(_NUM, text):
        if _UNIT_AFTER.match(text[m.end():]):
            continue
        before = text[max(0, m.start() - 6):m.start()].lower()
        if re.search(r"(ram|رام|ryzen|ps)\s*$", before):
            continue
        out.append(m)
    return out


def standalone_numbers(text: str) -> list[float]:
    text = normalize_digits(text)
    return [_to_number(m.group(1), m.group(2)) for m in _standalone_matches(text)]


def budget_numbers(text: str) -> list[float]:
    """Standalone numbers with a money/budget word nearby ("under 800", "500 دولار", "$1000")."""
    text = normalize_digits(text).lower()
    out = []
    for m in _standalone_matches(text):
        window = text[max(0, m.start() - 25):m.start()] + " " + text[m.end():m.end() + 14]
        if _BUDGET_CONTEXT.search(window) or m.group(2):
            out.append(_to_number(m.group(1), m.group(2)))
    return out


def extract_budget(text: str) -> tuple[float | None, float | None, bool]:
    t = normalize_digits(text).lower()
    nums = budget_numbers(t)
    if not nums:
        return None, None, False
    between = re.search(rf"(between|from|بين|من)\s*\$?\s*{_NUM}\s*\$?\s*(and|to|-|و|الى|إلى|ل)\s*\$?\s*{_NUM}", t)
    if between:
        lo = _to_number(between.group(2), between.group(3))
        hi = _to_number(between.group(5), between.group(6))
        return min(lo, hi), max(lo, hi), False
    if re.search(r"(around|about|approx|roughly|~|حوالي|حوالى|تقريبا|تقريباً|بحدود|في حدود)", t):
        v = nums[0]
        return round(v * 0.9, 2), round(v * 1.1, 2), True
    # prefer the number that directly follows a ceiling word ("... at $1. I want one under $700" -> 700)
    ceiling = re.search(rf"(under|below|less than|max(?:imum)?|up to|within|no more than|تحت|أقل من|اقل من|"
                        rf"لا يزيد عن|ما يزيد عن|لحد|حتى)\s*(of\s*)?[$€£₪]?\s*{_NUM}", t)
    if ceiling:
        return None, _to_number(ceiling.group(3), ceiling.group(4)), False
    if re.search(r"(over|above|more than|at least|min(imum)?|فوق|أكثر من|اكثر من|على الأقل)", t) and not re.search(
        r"(under|below|less than|max|تحت|أقل|اقل)", t
    ):
        return nums[0], None, False
    return None, nums[0], False


def extract_specs(text: str) -> list[SpecRequirement]:
    t = normalize_digits(text).lower()
    specs: list[SpecRequirement] = []
    ram = re.search(r"(\d+)\s*(gb|g|جيجا|غيغا)?\s*(ram|رام|ذاكرة)", t) or re.search(r"(ram|رام)\s*(\d+)", t)
    if ram:
        val = ram.group(1) if ram.group(1).isdigit() else ram.group(2)
        specs.append(SpecRequirement(name="ram_gb", operator=">=", value=val))
    for m in re.finditer(r"(\d+)\s*(tb|gb|تيرا|جيجا)\s*(ssd|storage|تخزين|hdd|مساحة)?", t):
        after = t[m.end():m.end() + 6]
        if re.match(r"\s*(ram|رام)", after) or (ram and m.start() == ram.start()):
            continue
        if m.group(3) or m.group(2) in ("tb", "تيرا"):
            gb = int(m.group(1)) * (1024 if m.group(2) in ("tb", "تيرا") else 1)
            specs.append(SpecRequirement(name="storage_gb", operator=">=", value=str(gb)))
            break
    screen = re.search(r"(\d+(?:\.\d+)?)\s*(inch|in\b|\"|بوصة|بوصه|انش|إنش)", t)
    if screen:
        specs.append(SpecRequirement(name="screen_inches", operator=">=", value=screen.group(1)))
    hz = re.search(r"(\d+)\s*(hz|هيرتز)", t)
    if hz:
        specs.append(SpecRequirement(name="refresh_hz", operator=">=", value=hz.group(1)))
    mah = re.search(r"(\d+)\s*mah", t)
    if mah:
        specs.append(SpecRequirement(name="battery_mah", operator=">=", value=mah.group(1)))
    mp = re.search(r"(\d+)\s*(mp|ميجابكسل|ميجا بكسل)", t)
    if mp:
        specs.append(SpecRequirement(name="camera_mp", operator=">=", value=mp.group(1)))
    cpu = re.search(r"\b(i[3579]|ryzen\s*[3579]|m[1-4](?:\s*(?:pro|max))?|snapdragon)\b", t)
    if cpu:
        specs.append(SpecRequirement(name="cpu", operator="contains", value=cpu.group(1)))
    if re.search(r"noise[\s-]*cancel|\banc\b|(عزل|إلغاء|الغاء)\s*(ال)?(ضوضاء|ضجيج|صوت)", t):
        specs.append(SpecRequirement(name="noise_cancelling", operator="=", value="yes"))
    return specs


def extract_brands(text: str) -> list[str]:
    lc = text.lower()
    found: list[str] = []
    for term, brand in BRANDS.items():
        if _contains_term(lc, term) and brand not in found:
            found.append(brand)
    return found


GENERIC_PRODUCT_WORDS = {
    "laptop", "laptops", "notebook", "ultrabook", "phone", "phones", "smartphone", "smartphones", "mobile", "tablet",
    "tablets", "headphone", "headphones", "earbuds", "earphones", "headset", "monitor", "monitors", "display",
    "smartwatch", "watch", "camera", "cameras", "charger", "mouse", "keyboard", "gaming", "wireless", "accessory",
}
_STOP_EN = {
    "i", "a", "an", "the", "want", "need", "looking", "for", "with", "and", "or", "under", "below", "less", "than",
    "around", "about", "between", "to", "up", "max", "budget", "my", "me", "please", "find", "best", "good", "cheap",
    "in", "stock", "available", "of", "at", "most", "usd", "dollars", "dollar", "price", "is", "it", "that", "who",
    "new", "buy", "show", "recommend", "compare", "some", "any", "which", "from", "over", "above", "least",
}


def _model_terms(query: str) -> str | None:
    """Brand/model words worth searching for ("macbook pro 14", "galaxy s10"), dropping filler and budget words."""
    text = normalize_digits(query).lower()
    tokens = re.findall(r"[a-z][a-z0-9\-]*|\d+[a-z]*", text)
    budget = {str(int(n)) if float(n).is_integer() else str(n) for n in budget_numbers(query)}
    kept: list[str] = []
    for i, t in enumerate(tokens):
        if t in _STOP_EN or t in GENERIC_PRODUCT_WORDS or t in budget or re.fullmatch(r"\d+(gb|tb|hz|mah|mp|k)", t):
            continue
        # a bare number only belongs to a model name when it follows a model word ("pro 14", "yoga 920")
        if t.isdigit() and not (i > 0 and kept and kept[-1] == tokens[i - 1] and not tokens[i - 1].isdigit()):
            continue
        kept.append(t)
    has_model = any(t in BRANDS or any(c.isdigit() for c in t) or t in {"macbook", "iphone", "galaxy", "pixel",
                    "ipad", "airpods", "thinkpad", "ideapad", "zenbook", "vivobook", "redmi", "xps"} for t in kept)
    return " ".join(kept[:4]) if kept and has_model else None


def parse_request(query: str) -> SearchRequest:
    """Rule-based intent extraction (no LLM)."""
    language = detect_language(query)
    category = detect_category(query)
    budget_min, budget_max, approximate = extract_budget(query)
    currency = detect_currency(query)
    ambiguities: list[str] = []
    assumptions = ["parsed by the rule-based fallback parser (LLM unavailable)"]
    if (budget_min or budget_max) and not currency:
        ambiguities.append("budget currency not specified")
    lc = query.lower()
    if budget_max is None and budget_min is None and re.search(
        r"(cheap|budget|affordable|not expensive|inexpensive|رخيص|مش غالي|سعر مناسب|اقتصادي|ارخص|أرخص)", lc
    ):
        ambiguities.append("budget described in words without a number")
    keywords: list[str] = []
    model_terms = _model_terms(query)
    if model_terms:
        keywords.append(model_terms)
    if category:
        if re.search(r"gaming|ألعاب|العاب|جيمنج|قيمنق|جيمنغ", lc):
            keywords.append(f"gaming {CATEGORY_KEYWORD_EN[category]}")
        keywords.append(CATEGORY_KEYWORD_EN[category])
    # A brand/model ("Samsung Galaxy S10") is searchable even without a category word.
    needs_clarification = category is None and not model_terms
    question = None
    if needs_clarification:
        question = (
            "ما نوع المنتج الذي تبحث عنه (مثلاً لابتوب، جوال، سماعات)؟ وما ميزانيتك وعملتها؟"
            if language == "ar"
            else "What type of product are you looking for (e.g. laptop, phone, headphones), and what is your budget?"
        )
    return SearchRequest(
        raw_query=query,
        language=language,  # type: ignore[arg-type]
        category=category,
        keywords=keywords,
        brands=extract_brands(query),
        budget_min=budget_min,
        budget_max=budget_max,
        currency=currency,
        budget_is_approximate=approximate,
        specs=extract_specs(query),
        must_be_in_stock=bool(re.search(r"in stock|available now|متوفر|متاح|موجود", lc)),
        ambiguities=ambiguities,
        assumptions=assumptions,
        needs_clarification=needs_clarification,
        clarification_question=question,
    )
