"""Platform rules: the single source for prompt guidance, format checks, previews and export formatting.

`max_chars` is the platform's hard limit for a post; `target_chars` is our house style (what we ask the model for and
warn above). Hashtag ranges are house style too, not platform rules.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Platform:
    key: str
    label: str
    max_chars: int
    target_chars: int
    hashtags: tuple[int, int]
    guidance: str
    formats: tuple[str, ...]
    creative_size: tuple[int, int]


PLATFORMS: dict[str, Platform] = {p.key: p for p in (
    Platform("instagram", "Instagram", 2200, 600, (3, 8),
             "Visual first. Hook in the first line (it is cut after about 125 characters), short lines, 1-3 emoji, "
             "hashtags in a block at the end.", ("post", "carousel", "reel", "story"), (1080, 1350)),
    Platform("facebook", "Facebook", 63206, 700, (0, 3),
             "Conversational, 2-3 short paragraphs, may end with a question. Few hashtags.",
             ("post", "video", "story"), (1200, 1200)),
    Platform("x", "X", 280, 260, (0, 2),
             "One tight message. The whole post including hashtags must stay under 260 characters.",
             ("post", "thread"), (1600, 900)),
    Platform("linkedin", "LinkedIn", 3000, 900, (2, 5),
             "Professional. Start with a business problem, then the value, 2-4 short paragraphs, no slang, at most one "
             "emoji.", ("post", "document", "video"), (1200, 1200)),
    Platform("tiktok", "TikTok", 2200, 200, (2, 5),
             "Short, energetic caption that complements a vertical video.", ("video", "photo"), (1080, 1920)),
)}


def clean_hashtag(tag: str) -> str:
    """'#Olive Oil!' -> '#Olive_Oil' (platforms end a hashtag at a space or punctuation)."""
    core = re.sub(r"[^\w]+", "_", tag.strip().lstrip("#")).strip("_")
    return f"#{core}" if core else ""


def _sentence(part: str) -> str:
    """Platforms that join everything in one paragraph need a full stop between the parts."""
    return part if not part or re.search(r"[.!?؟…:،,—–-]$|[^\w\s\"')»”]$", part) else part + "."


def render_caption(platform: str, body: dict[str, Any]) -> str:
    """The exact text a person would paste into the platform."""
    parts = [body.get("hook", "").strip(), body.get("body", "").strip(), body.get("cta", "").strip()]
    tags = " ".join(t for t in (clean_hashtag(h) for h in body.get("hashtags", [])) if t)
    if platform == "x":
        return " ".join(p for p in [_sentence(parts[0]), _sentence(parts[1]), parts[2], tags] if p)
    if platform == "tiktok":
        return "\n".join(p for p in [" ".join(p for p in [_sentence(parts[0]), _sentence(parts[1]), parts[2]] if p), tags] if p)
    return "\n\n".join(p for p in [*parts, tags] if p)


_URL = re.compile(r"https?://\S+|www\.\S+")


def post_length(platform: str, text: str) -> int:
    """Characters as the platform counts them. X counts a link as 23 and emoji/CJK as 2 (Arabic and Latin as 1)."""
    text = unicodedata.normalize("NFC", text)
    if platform != "x":
        return len(text)
    links = _URL.findall(text)
    rest = _URL.sub("", text)
    return 23 * len(links) + sum(1 if (o := ord(c)) <= 0x10FF or 0x2000 <= o <= 0x200D or 0x2010 <= o <= 0x201F
                                 or 0x2032 <= o <= 0x2037 else 2 for c in rest)


def public_spec() -> list[dict[str, Any]]:
    return [{"key": p.key, "label": p.label, "max_chars": p.max_chars, "target_chars": p.target_chars,
             "hashtags": list(p.hashtags), "guidance": p.guidance, "formats": list(p.formats),
             "creative_size": list(p.creative_size)} for p in PLATFORMS.values()]
