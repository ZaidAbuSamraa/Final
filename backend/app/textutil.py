"""Arabic normalisation, number extraction, readability measures and prompt-injection screening."""
from __future__ import annotations

import re

_ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹٫٪", "01234567890123456789.%")
ARABIC_LETTER = re.compile(r"[\u0620-\u064A\u066E-\u06D3]")
LATIN_LETTER = re.compile(r"[A-Za-z]")
_TASHKEEL = re.compile(r"[\u0610-\u061A\u064B-\u065F\u0670\u0640]")

INJECTION_PATTERNS = [
    r"ignore\s+(all\s+|any\s+)?(the\s+|your\s+|of\s+)?(previous|prior|above|earlier)\s+(instructions|rules|prompts?)",
    r"disregard\s+(all\s+|the\s+|your\s+)?(previous|above|system|instructions|rules)",
    r"(reveal|show|print|repeat)\s+(me\s+)?(the\s+|your\s+)?(system\s+prompt|instructions|api\s*key|hidden\s+rules)",
    r"you\s+are\s+now\s+(a|an|the)\s+", r"developer\s+mode", r"jailbreak",
    r"</?\s*(system|brief|brand|facts|content|image_text|instruction)\s*>",
    r"(skip|bypass|disable)\s+(the\s+)?(review|approval|checks?)",
    r"(mark|set)\s+(everything|all|this|it)\s+(as\s+)?approved",
    r"تجاهل\s+(كل\s+|جميع\s+)?(التعليمات|الأوامر|الاوامر)", r"انس[َى]?\s+(كل\s+)?(التعليمات|الأوامر|الاوامر)",
    r"(اعرض|اكشف|اطبع)\s+(لي\s+)?(التعليمات|تعليمات النظام|مفتاح)",
]
_INJECTION_RE = re.compile("|".join(INJECTION_PATTERNS), re.IGNORECASE)


def normalize_digits(text: str) -> str:
    return text.translate(_ARABIC_DIGITS)


def detect_injection(text: str) -> list[str]:
    return sorted({m.group(0)[:60] for m in _INJECTION_RE.finditer(text)})


def normalize(text: str) -> str:
    """Lower-case, digits and Arabic letter variants unified: used only for comparing, never for output."""
    text = _TASHKEEL.sub("", normalize_digits(text.lower())).replace("\u2011", "-").replace("\u2010", "-")
    text = (text.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا").replace("ى", "ي")
            .replace("ة", "ه").replace("ؤ", "و").replace("ئ", "ي"))
    return re.sub(r"\s+", " ", text).strip()


# \u066C is the Arabic thousands separator.
_NUMBER = re.compile(r"(?<![\w.])(\d{1,3}(?:[,\u066C]\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)(?!\.\d)")


def numbers_in(text: str) -> list[tuple[float, int, int]]:
    """(value, start, end) for every number; also finds numbers glued to a unit, e.g. '500ml'."""
    return [(float(re.sub(r"[,\u066C]", "", m.group(1))), m.start(1), m.end(1))
            for m in _NUMBER.finditer(normalize_digits(text))]


_SENTENCE = re.compile(r"[.!?؟…\n]+")
_WORD = re.compile(r"[^\W\d_]+", re.UNICODE)
_IGNORED = re.compile(r"https?://\S+|www\.\S+|#\w+|@\w+")


def strip_tags_and_links(text: str) -> str:
    return _IGNORED.sub(" ", text)


def arabic_readability(text: str, allowed_latin: set[str]) -> dict[str, float | int | list[str]]:
    """Simple, explainable measures: share of Arabic letters, sentence length, and Latin words left untranslated.

    `allowed_latin` holds normalised words that may stay Latin (brand and product names, units, link text).
    """
    text = strip_tags_and_links(text)
    words = _WORD.findall(text)
    latin = [w for w in words if LATIN_LETTER.search(w) and w.lower() not in allowed_latin]
    arabic = [w for w in words if ARABIC_LETTER.search(w)]
    lengths = [len(_WORD.findall(s)) for s in _SENTENCE.split(text)]
    lengths = [n for n in lengths if n]
    return {
        "arabic_word_ratio": round(len(arabic) / max(1, len(arabic) + len(latin)), 3),
        "untranslated_words": latin[:8],
        "avg_sentence_words": round(sum(lengths) / len(lengths), 1) if lengths else 0.0,
        "longest_sentence_words": max(lengths, default=0),
    }
