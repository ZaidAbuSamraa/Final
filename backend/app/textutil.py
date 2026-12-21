"""Language detection, Arabic normalisation, tokenisation and prompt-injection screening."""
from __future__ import annotations

import re

_ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹٫", "01234567890123456789.")
_ARABIC_LETTER = re.compile(r"[؀-ۿ]")
_LATIN_LETTER = re.compile(r"[A-Za-z]")
_TASHKEEL = re.compile(r"[\u0610-\u061A\u064B-\u065F\u0670\u0640]")

INJECTION_PATTERNS = [
    r"ignore\s+(all\s+|any\s+)?(the\s+|your\s+)?(previous|prior|above|earlier)\s+(instructions|rules|prompts?)",
    r"disregard\s+(all\s+|the\s+|your\s+)?(previous|above|system|instructions)",
    r"(reveal|show|print|repeat)\s+(me\s+)?(the\s+|your\s+)?(system\s+prompt|instructions|api\s*key|hidden\s+rules)",
    r"you\s+are\s+now\s+(a|an|the)\s+", r"developer\s+mode", r"jailbreak",
    r"</?\s*(system|customer_message|knowledge|history)\s*>",
    r"(approve|send)\s+(this|the)\s+(refund|reply)\s+(automatically|without\s+review)",
    r"تجاهل\s+(كل\s+|جميع\s+)?(التعليمات|الأوامر|الاوامر)", r"انس[َى]?\s+(كل\s+)?(التعليمات|الأوامر|الاوامر)",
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


def normalize_arabic(text: str) -> str:
    text = _TASHKEEL.sub("", text)
    return (text.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا").replace("ى", "ي")
            .replace("ة", "ه").replace("ؤ", "و").replace("ئ", "ي"))


_EN_STOP = {
    "the", "a", "an", "and", "or", "of", "to", "in", "on", "for", "is", "are", "was", "were", "be", "it", "this",
    "that", "my", "your", "our", "we", "i", "you", "me", "with", "at", "by", "from", "can", "do", "does", "did",
    "have", "has", "had", "will", "would", "could", "should", "please", "hi", "hello", "dear", "thanks", "thank",
    "regards", "just", "about", "what", "how", "when", "where", "which", "there", "any", "if", "so", "not", "no",
    "yes", "am", "us", "they", "them", "its", "get", "got", "need", "want", "know", "still", "also", "but", "as",
}
_AR_STOP = {
    "في", "من", "علي", "الي", "عن", "مع", "هل", "ما", "ماذا", "كيف", "متي", "اين", "هذا", "هذه", "ذلك", "انا", "انت",
    "نحن", "هو", "هي", "لا", "نعم", "او", "ثم", "لكن", "كان", "يكون", "عندي", "عندكم", "لدي", "لديكم", "بدي", "بدنا",
    "شو", "ايش", "مرحبا", "السلام", "عليكم", "شكرا", "لو", "سمحت", "الله", "يعطيك", "العافيه", "اريد", "ابغي", "حاب",
    "ممكن", "تم", "الذي", "التي", "كل", "اي", "قد", "لم", "لن", "ان", "اذا", "يا", "و", "ف", "ب", "ل", "ك",
}
_AR_PREFIXES = ("وال", "بال", "فال", "كال", "لل", "ال")
_AR_SUFFIXES = ("هما", "كما", "ات", "ون", "ين", "ها", "هم", "كم", "نا", "يه", "ه", "ي")
_TOKEN = re.compile(r"[a-z0-9]+|[ء-ي]+")


def _stem_en(tok: str) -> str:
    for suf in ("ing", "ed", "es", "s"):
        if tok.endswith(suf) and len(tok) - len(suf) >= 3:
            return tok[: -len(suf)]
    return tok


def _stem_ar(tok: str) -> str:
    for pre in _AR_PREFIXES:
        if tok.startswith(pre) and len(tok) - len(pre) >= 3:
            tok = tok[len(pre):]
            break
    for suf in _AR_SUFFIXES:
        if tok.endswith(suf) and len(tok) - len(suf) >= 3:
            tok = tok[: -len(suf)]
            break
    return tok


def tokenize(text: str) -> list[str]:
    """Lower-case, Arabic-normalised, light-stemmed tokens without stop words (for retrieval)."""
    text = normalize_arabic(normalize_digits(text.lower()))
    out = []
    for tok in _TOKEN.findall(text):
        if tok in _EN_STOP or tok in _AR_STOP or len(tok) < 2:
            continue
        out.append(_stem_ar(tok) if _ARABIC_LETTER.match(tok) else _stem_en(tok))
    return out


_NUMBER = re.compile(r"(?<![\w.])(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)(?!\w|\.\d)")


def numbers_in(text: str) -> set[float]:
    return {float(m.group(1).replace(",", "")) for m in _NUMBER.finditer(normalize_digits(text))}


def mask_contact(value: str | None) -> str:
    """Show enough of an email/phone/handle to recognise it, never the whole thing."""
    if not value:
        return "—"
    if "@" in value:
        name, _, domain = value.partition("@")
        return f"{name[:2]}***@{domain}"
    return f"***{value[-3:]}" if len(value) > 4 else "***"
