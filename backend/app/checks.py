"""Deterministic content review: the part of the checklist that code can verify exactly.

Each issue names the checklist item it belongs to (accuracy / relevance / brand_tone / format) and its severity:
- block: triggers an automatic revision, and approval then needs a written override by a person;
- warn:  shown to the reviewer.
The AI reviewer (a second model) adds findings that need judgement; `merge_ai_review` verifies them first.
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from typing import Any

from .platforms import PLATFORMS, clean_hashtag, post_length, render_caption
from .schemas import CampaignBrief, ItemReview
from .textutil import (ARABIC_LETTER, arabic_readability, detect_injection, normalize,
                       normalize_digits, numbers_in, strip_tags_and_links)

Issue = dict[str, Any]


def issue(code: str, severity: str, checklist: str, field: str, message: str, quote: str = "",
          source: str = "rule") -> Issue:
    return {"code": code, "severity": severity, "checklist": checklist, "field": field, "message": message,
            "quote": quote[:200], "source": source}


# Claims that need evidence. A group is allowed only when the brief's facts contain it (in either language).
CLAIM_GROUPS: dict[str, tuple[str, ...]] = {
    "superlative": (r"\b(?:the\s+)?best\b(?!\s+(?:regards|wishes))", r"#\s?1\b", r"\bnumber\s+one\b", r"\bno\.\s?1\b",
                    r"\bcheapest\b", r"\blowest\s+price", r"\bworld[- ]class\b", r"\bunbeatable\b", r"\bperfect\b",
                    r"(?<!\w)[وبف]?الافضل(?!\w)", r"(?<!\w)و?افضل\s+(?![لبومف]|من\b|في\b)\w+", r"رقم\s+(?:واحد|1)(?!\w)",
                    r"(?<!\w)[وب]?الارخص(?!\w)", r"لا\s+مثيل\s+ل"),
    "guarantee": (r"\bguarantee", r"\brisk[- ]free\b", r"\b100\s?%", r"(?<!\w)و?مضمون", r"(?<!\w)و?[نيت]ضمن(?!\w)",
                  r"\bno\s+(?:hidden|surprise)\s+(?:costs?|fees|charges)", r"(?:بدون|بلا)\s+(?:اي\s+)?(?:مفاجات|(?:رسوم|تكاليف)\s+خفيه)",
                  r"بلا\s+مخاطر", r"بدون\s+مخاطر", r"100\s?%"),
    "health": (r"\bcures?\b", r"\bheals?\b", r"\bhealthier\b", r"\bboosts?\s+(?:your\s+)?(?:immunity|health)",
               r"\bprevents?\s+(?:disease|cancer|diabetes)", r"\bheart[- ]healthy\b", r"\bgood\s+for\s+your\s+health",
               r"(?<!\w)[وي]?يعالج", r"(?<!\w)[وي]?يشفي", r"يقوي\s+المناعه", r"يحمي\s+من\s+(?:الامراض|السرطان|السكري)",
               r"مفيد\s+للصحه", r"صحي(?:ه)?\s+(?:100|تمام)"),
    "certified": (r"\bcertified\b", r"\bclinically\b", r"\bscientifically\b", r"\baward[- ]winning\b",
                  r"\bapproved\s+by\b", r"(?<!\w)معتمد(?:ه)?\s+(?:من|دوليا|عالميا)", r"مثبت\s+علميا", r"حا[يئ]زه?\s+علي"),
    "organic": (r"\borganic\b", r"\bchemical[- ]free\b", r"(?<!\w)ال?عضوي(?:ه)?(?!\w)", r"خال(?:ي|ٍ)?\s+من\s+(?:المواد\s+)?الكيم"),
    "natural or sustainable": (r"\ball[- ]natural\b", r"\b100% natural\b", r"\bnatural\s+(?:product|ingredient|oil|food)", r"\bpure\b",
                               r"\bsustainab", r"\beco[- ]friendly\b", r"(?<!\w)(?:ال)?طبيعي(?:ه)?(?!\w)", r"(?<!\w)(?:ال)?مستدام",
                               r"صديق(?:ه)?\s+للبييه"),
    "handmade": (r"\bhand[- ]?(?:picked|made|crafted|harvested)\b", r"\bby\s+hand\b", r"يدوي(?:ه)?\s+الصنع",
                 r"(?:مصنوع|صنع|قطف|مقطوف|حصاد)\w*\s+(?:يدوي|باليد)"),
    "exclusive": (r"\bonly\s+(?:one|brand|product|app)\s+(?:that|in)", r"\bexclusive\b", r"(?<!\w)الوحيد(?:ه)?(?!\w)",
                  r"(?<!\w)حصري(?:ه|ا)?(?!\w)"),
    "social_proof": (r"\btrusted\s+by\b", r"\bthousands\s+of\s+(?:customers|clinics|users)",
                     r"\bcustomers\s+(?:love|say)\b", r"يثق\s+(?:به|بها|بنا)", r"(?<!\w)الاف\s+(?:العملاء|العيادات|المستخدمين)"),
}
_CLAIMS = {k: re.compile("|".join(v), re.IGNORECASE) for k, v in CLAIM_GROUPS.items()}
_PLACEHOLDER = re.compile(r"\[[^\]]{2,40}\]|\{\{?[^}]{1,40}\}?\}|lorem ipsum|\bTODO\b|\bXX+\b|<[^>]{1,30}>", re.IGNORECASE)
_URL = re.compile(r"(?:https?://|www\.)[^\s،؛)]+", re.IGNORECASE)
_CONTACT = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+|(?<!\d)\+?\d[\d\s-]{7,}\d(?!\d)")
_UNIT_AFTER = re.compile(r"\s*(?:%|[$€£₪]|usd|ils|eur|ml|l\b|kg|g\b|gb|hours?|days?|weeks?|months?|years?|minutes?|users?|"
                         r"دولار|شيكل|مل\b|لتر|كغم?|غرام|ساع|يوم|ايام|أيام|اسبوع|أسبوع|شهر|اشهر|أشهر|سن[ةو]|عام|دقيق|مستخدم)",
                         re.IGNORECASE)
_ALWAYS_LATIN = {"ml", "kg", "gb", "wifi", "app", "ios", "android", "pdf", "qr", "sms", "whatsapp", "google", "usb",
                 "x", "instagram", "facebook", "linkedin", "tiktok", "online"}


@lru_cache(maxsize=256)
def _term_re(term: str) -> re.Pattern[str]:
    t = re.escape(normalize(term)).replace(r"\ ", r"\s+")
    if ARABIC_LETTER.search(term):  # allow attached particles: و، ف، ب، ل، ك، ال
        return re.compile(rf"(?<!\w)[وفبلك]?(?:ال|لل)?{t}(?!\w)")
    return re.compile(rf"(?<!\w){t}(?!\w)")


def contains(text: str, term: str) -> bool:
    return bool(term.strip()) and bool(_term_re(term).search(normalize(text)))


def texts(kind: str, language: str, body: dict[str, Any]) -> list[tuple[str, str, str]]:
    """(language, field, text) for every customer-facing text of an item. Planning notes are not customer-facing."""
    if kind in ("headlines", "ctas"):
        return [(language, f"variants.{i}", v) for i, v in enumerate(body["variants"])]
    if kind == "description":
        return [(language, f, body[f]) for f in ("short", "long")]
    if kind == "caption":
        return [(language, f, body[f]) for f in ("hook", "body", "cta") if body[f]]
    return [(lang, f"{lang}.{f}", body[lang][f]) for lang in ("ar", "en") if body.get(lang) for f in ("theme", "caption")]


def full_text(kind: str, language: str, body: dict[str, Any]) -> str:
    parts = [t for _, _, t in texts(kind, language, body)]
    tags = body.get("hashtags") or [t for lang in ("ar", "en") if body.get(lang) for t in body[lang]["hashtags"]]
    return "\n".join(parts + [" ".join(tags)])


def _sources(brief: CampaignBrief) -> str:
    return "\n".join([*brief.fact_list.values(), brief.description, brief.audience, brief.product_name,
                      brief.product_name_ar])


def _accuracy(brief: CampaignBrief, lang: str, field: str, text: str) -> list[Issue]:
    out: list[Issue] = []
    source = _sources(brief)
    known = {v for v, _, _ in numbers_in(source)}
    percents = {float(m) for m in re.findall(r"(\d+(?:\.\d+)?)\s?%", normalize_digits(source))}
    plain = _CONTACT.sub(" ", _URL.sub(" ", normalize_digits(text)))
    for value, start, end in numbers_in(plain):
        quote = plain[max(0, start - 15): end + 15].strip()
        if re.match(r"\s?%", plain[end:]) and value not in percents:
            out.append(issue("unsupported_number", "block", "accuracy", field,
                             f"{value:g}% is not in the brief's facts", quote))
        elif value not in known:
            has_unit = bool(_UNIT_AFTER.match(plain[end:])) or bool(re.search(r"[$€£₪]\s?$", plain[:start]))
            severity = "warn" if value <= 10 and not has_unit else "block"
            out.append(issue("unsupported_number", severity, "accuracy", field,
                             f"the number {value:g} is not in the brief's facts", quote))
    normalized, facts = normalize(text), normalize(source)
    for group, pattern in _CLAIMS.items():
        m = pattern.search(normalized)
        if m and not pattern.search(facts):
            out.append(issue("unsupported_claim", "block", "accuracy", field,
                             f"{group.replace('_', ' ')} claim without evidence in the brief", m.group(0)))
    allowed = str(brief.link).rstrip("/").lower() if brief.link else ""
    for m in _URL.finditer(text):
        url = m.group(0).rstrip(".,!؟/").lower()
        if not allowed or url.removeprefix("https://").removeprefix("http://") != allowed.split("://", 1)[-1]:
            out.append(issue("unknown_link", "block", "accuracy", field, "link is not the one in the brief", m.group(0)))
    for m in _CONTACT.finditer(normalize_digits(_URL.sub(" ", text))):
        if m.group(0).strip() not in normalize_digits(source):
            out.append(issue("unknown_contact", "block", "accuracy", field, "contact detail is not in the brief",
                             m.group(0)))
    return out


def _language(brief: CampaignBrief, brand: Any, lang: str, field: str, text: str) -> list[Issue]:
    clean = strip_tags_and_links(text)
    if lang == "en":
        if found := re.findall(r"[\u0600-\u06FF]+", clean):
            return [issue("wrong_language", "block", "format", field, "English text contains Arabic words", " ".join(found))]
        return []
    names = " ".join([brand.name, brief.product_name, *brief.must_include, str(brief.link or "")])
    allowed = _ALWAYS_LATIN | {w.lower() for w in re.findall(r"[A-Za-z]+", names)}
    allowed |= {w.lower() for w in re.findall(r"\b[A-Z][A-Z0-9]{1,5}\b", _sources(brief))}  # acronyms in the facts
    r = arabic_readability(text, allowed)
    out: list[Issue] = []
    if r["arabic_word_ratio"] < 0.85 and r["untranslated_words"]:
        out.append(issue("arabic_mixed_with_latin", "block", "format", field,
                         "Arabic text has untranslated words: " + ", ".join(r["untranslated_words"])))
    elif r["untranslated_words"]:
        out.append(issue("arabic_mixed_with_latin", "warn", "format", field,
                         "Latin words in Arabic text: " + ", ".join(r["untranslated_words"])))
    if r["longest_sentence_words"] > 35 or r["avg_sentence_words"] > 22:
        out.append(issue("arabic_long_sentences", "warn", "format", field,
                         f"long sentences (average {r['avg_sentence_words']}, longest {r['longest_sentence_words']} words)"))
    return out


def _brand_tone(brand: Any, field: str, text: str) -> list[Issue]:
    return [issue("banned_term", "block", "brand_tone", field, f"banned by the brand: “{term}”", term)
            for term in brand.banned_terms if contains(text, term)]


def _mentions_brand(brief: CampaignBrief, brand: Any, text: str) -> bool:
    return any(contains(text, n) for n in (brand.name, brand.name_ar, brief.product_name, brief.product_name_ar) if n)


def _format(kind: str, language: str, platform: str | None, body: dict[str, Any], brand: Any) -> list[Issue]:
    out: list[Issue] = []
    if kind in ("headlines", "ctas"):
        norm = [normalize(v) for v in body["variants"]]
        if len(set(norm)) < len(norm):
            out.append(issue("duplicate_variant", "warn", "format", "variants", "two variants are the same"))
        limit = 80 if kind == "headlines" else 40
        out += [issue("too_long", "warn", "format", f"variants.{i}", f"{len(v)} characters (aim for {limit} or fewer)", v)
                for i, v in enumerate(body["variants"]) if len(v) > limit]
    if kind not in ("caption", "plan_day") or not platform:
        return out
    spec = PLATFORMS[platform]
    if kind == "caption":
        posts = [("post", render_caption(platform, body), body["hashtags"])]
    else:
        posts = [(f"{lang}.caption", render_caption(platform, body[lang] | {"body": body[lang]["caption"]}), body[lang]["hashtags"])
                 for lang in ("ar", "en") if body.get(lang)]
    low, high = spec.hashtags
    for field, post, tags in posts:
        n = post_length(platform, post)
        if n > spec.max_chars:
            out.append(issue("over_platform_limit", "block", "format", field,
                             f"{n} characters; {spec.label} allows {spec.max_chars}"))
        elif platform != "x" and n > spec.target_chars * 1.25:
            out.append(issue("longer_than_target", "warn", "format", field,
                             f"{n} characters; our target for {spec.label} is about {spec.target_chars}"))
        if len(tags) > high:
            out.append(issue("too_many_hashtags", "block", "format", "hashtags", f"{len(tags)} hashtags; {spec.label} style is {low}-{high}"))
        elif len(tags) < low and kind == "caption":
            out.append(issue("too_few_hashtags", "warn", "format", "hashtags", f"{len(tags)} hashtags; {spec.label} style is {low}-{high}"))
    if kind == "caption":
        if body["hook"] and normalize(body["body"]).startswith(normalize(body["hook"]).rstrip(".!؟?، ")):
            out.append(issue("repeated_hook", "block", "format", "body", "the body repeats the first line", body["hook"]))
        have = {t.lower() for t in body["hashtags"]}
        for tag in brand.required_hashtags:
            if tag.lower() not in have:
                out.append(issue("missing_brand_hashtag", "block", "brand_tone", "hashtags", f"brand hashtag {tag} is missing"))
    return out


_NUMBER_WORDS = {2: "two|اثنين|اثنتين|زجاجتين", 3: "three|ثلاثه?", 4: "four|اربعه?", 5: "five|خمسه?", 6: "six|سته?", 7: "seven|سبعه?",
                 8: "eight|ثمان(?:ي|يه)?", 9: "nine|تسعه?", 10: "ten|عشره?"}


def _incomplete_offer(brief: CampaignBrief, text: str) -> list[str]:
    """An offer that is quoted must be quoted with its conditions: if some of its numbers (minimum order, end date) are in
    the text, all of them must be. The year may be left out."""
    wanted = {n for n, _, _ in numbers_in(brief.offer) if n < 1900}
    plain = normalize(text)
    found = {n for n, _, _ in numbers_in(text)} | {n for n, words in _NUMBER_WORDS.items()
                                                   if n in wanted and re.search(rf"(?<!\w)[وفبلك]?(?:ال)?(?:{words})(?!\w)", plain)}
    mentions_offer = wanted & found and re.search(r"\bfree\b|\boffer\b|\bdiscount|مجان|خصم|عرض", plain)
    return [f"{n:g}" for n in sorted(wanted - found)] if mentions_offer else []


def _leaked_guide(text: str, guides: tuple[str, ...], words: int = 5) -> str | None:
    """Five words in a row copied from the internal writing guide: a model sometimes returns its instructions as copy."""
    def runs(t: str) -> list[str]:
        tokens = re.findall(r"\w+", normalize(t))
        return [" ".join(tokens[i:i + words]) for i in range(len(tokens) - words + 1)]
    internal = {r for g in guides for r in runs(g)}
    return next((r for r in runs(text) if r in internal), None)


def check_item(kind: str, language: str, platform: str | None, body: dict[str, Any], brief: CampaignBrief,
               brand: Any, guides: tuple[str, ...] = ()) -> list[Issue]:
    """All deterministic checks for one content item. `guides`: internal writing instructions that must not be published."""
    if kind == "plan_day":
        platform = body["platform"]
    out: list[Issue] = []
    all_texts = texts(kind, language, body)
    for lang, field, text in all_texts:
        out += _accuracy(brief, lang, field, text)
        out += _brand_tone(brand, field, text)
        out += _language(brief, brand, lang, field, text)
        if leak := _leaked_guide(text, (brand.voice, *guides)):
            out.append(issue("internal_guidance", "block", "relevance", field, "repeats the internal writing guide instead of "
                             f"speaking to the customer: “{leak}”"))
        if m := _PLACEHOLDER.search(text):
            out.append(issue("placeholder", "block", "format", field, "unfilled placeholder", m.group(0)))
        if detect_injection(text):
            out.append(issue("injected_text", "block", "accuracy", field, "looks like instructions, not marketing copy",
                             detect_injection(text)[0]))
    tags = body.get("hashtags") or [t for lang in ("ar", "en") if body.get(lang) for t in body[lang].get("hashtags", [])]
    for tag in tags:
        words = clean_hashtag(tag).lstrip("#").replace("_", " ")
        out += _brand_tone(brand, "hashtags", words)
        out += [x for x in _accuracy(brief, language, "hashtags", words) if x["code"] == "unsupported_claim"]
    if brief.offer and kind in ("caption", "description", "plan_day"):
        for lang in dict.fromkeys(x[0] for x in all_texts):
            if missing := _incomplete_offer(brief, " ".join(t for l, _, t in all_texts if l == lang)):
                out.append(issue("incomplete_offer", "block", "accuracy", lang if kind == "plan_day" else "post", "the offer is mentioned "
                                 f"without all its conditions (missing: {', '.join(missing)}). Offer: {brief.offer}"))
    if "fact_ids" in body:
        unknown = sorted(set(body["fact_ids"]) - set(brief.fact_list))
        if unknown:
            out.append(issue("unknown_fact", "block", "accuracy", "fact_ids", f"cites facts that do not exist: {', '.join(unknown)}"))
        elif not body["fact_ids"] and kind != "plan_day":
            out.append(issue("no_fact_cited", "warn", "accuracy", "fact_ids", "no fact is cited"))
    if kind in ("caption", "description"):
        text = full_text(kind, language, body)
        if not _mentions_brand(brief, brand, strip_tags_and_links(text)):
            out.append(issue("brand_not_named", "block", "relevance", "post", f"write “{brand.name_ar if language == 'ar' else brand.name}” in the text (a hashtag does not count)"))
        if kind == "caption":
            for phrase in brief.must_include:
                phrase_lang = "ar" if ARABIC_LETTER.search(phrase) else "en"
                if phrase_lang == language and not contains(text, phrase):
                    out.append(issue("missing_phrase", "block", "relevance", "post", f"the required phrase must appear word for word: “{phrase}”"))
    out += _format(kind, language, platform, body, brand)
    return out


def merge_ai_review(review: ItemReview, item_text: str) -> tuple[list[Issue], int]:
    """AI findings as issues. A finding is kept only if the text it quotes really is in the item, so an invented
    quote can neither block content nor mislead the reviewer. Returns (issues, number dropped)."""
    haystack, out, dropped = normalize(item_text), [], 0
    for f in review.findings:
        quote = normalize(f.quote.strip(" \"'“”«»…."))
        same = normalize(re.sub(r"^\s*(?:replace|change|rewrite)\s+(?:it\s+)?(?:with|to|as)\b", "", f.suggestion, flags=re.I)
                         .strip(" \"'“”«»….:")) == quote
        if not quote or quote not in haystack or same:  # "same": the correction changes nothing
            dropped += 1
            continue
        severity = "block" if f.checklist == "accuracy" else "warn"
        message = f.problem.strip() + (f" Suggestion: {f.suggestion.strip()}" if f.suggestion.strip() else "")
        out.append(issue("ai_review", severity, f.checklist, "text", message[:500], f.quote, source="ai"))
    return out, dropped


def blocking(issues: list[Issue]) -> list[Issue]:
    return [i for i in issues if i["severity"] == "block"]


def compact(body: dict[str, Any]) -> str:
    return json.dumps(body, ensure_ascii=False, separators=(",", ":"))
