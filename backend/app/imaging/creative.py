"""Composes ad creatives: campaign copy + brand colours + (optionally) an AI-generated background.

Three layouts give comparable A/B/C variants. Text is drawn from the reviewed copy, never by the image model, so
the Arabic is always correct. Pillow's own shaping needs a system library, so Arabic is shaped and reordered here.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from arabic_reshaper import ArabicReshaper
from bidi import get_display
from PIL import Image, ImageDraw, ImageFont, ImageOps

from ..config import BACKEND_DIR
from . import AI_LABEL

FONTS: Path = BACKEND_DIR / "assets" / "fonts"
LAYOUTS = ("overlay", "split", "card")
_RESHAPER = ArabicReshaper({"use_unshaped_instead_of_isolated": True, "delete_harakat": True, "support_ligatures": True})


@lru_cache(maxsize=64)
def font(size: int, bold: bool = True) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(FONTS / ("Cairo-Bold.ttf" if bold else "Cairo-Regular.ttf")), size)


def shape(text: str, rtl: bool) -> str:
    """Logical text -> visual order with joined letters."""
    return get_display(_RESHAPER.reshape(text), base_dir="R") if rtl else text


def _width(text: str, f: ImageFont.FreeTypeFont, rtl: bool) -> float:
    return f.getlength(shape(text, rtl))


def wrap(text: str, f: ImageFont.FreeTypeFont, max_width: int, rtl: bool) -> list[str]:
    lines: list[str] = []
    for word in text.split():
        candidate = f"{lines[-1]} {word}" if lines else word
        if lines and _width(candidate, f, rtl) <= max_width:
            lines[-1] = candidate
        else:
            lines.append(word)
    return lines


def fit(text: str, max_width: int, max_height: int, start: int, rtl: bool) -> tuple[ImageFont.FreeTypeFont, list[str], int]:
    """Largest font size at which the wrapped text fits the box."""
    size = start
    while True:
        f = font(size)
        lines = wrap(text, f, max_width, rtl)
        height = int(size * 1.35) * len(lines)
        if (height <= max_height and all(_width(x, f, rtl) <= max_width for x in lines)) or size <= 18:
            return f, lines, int(size * 1.35)
        size -= 2


def _rgb(color: str) -> tuple[int, int, int]:
    return tuple(int(color[i:i + 2], 16) for i in (1, 3, 5))  # type: ignore[return-value]


def _luminance(color: tuple[int, int, int]) -> float:
    c = [v / 255 / 12.92 if v / 255 <= 0.03928 else ((v / 255 + 0.055) / 1.055) ** 2.4 for v in color]
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]


def readable_on(background: str) -> tuple[int, int, int]:
    """Black or white, whichever has more contrast on the brand colour."""
    lum = _luminance(_rgb(background))
    return (255, 255, 255) if 1.05 / (lum + 0.05) >= (lum + 0.05) / 0.05 else (20, 20, 20)


def _text(d: ImageDraw.ImageDraw, box: tuple[int, int, int, int], text: str, start: int, fill, rtl: bool) -> int:
    """Draw wrapped text in the box (right-aligned for Arabic); returns the y below the last line."""
    x0, y0, x1, y1 = box
    f, lines, step = fit(text, x1 - x0, y1 - y0, start, rtl)
    y = y0
    for line in lines:
        d.text((x1 if rtl else x0, y), shape(line, rtl), font=f, fill=fill, anchor="ra" if rtl else "la")
        y += step
    return y


def _pill(d: ImageDraw.ImageDraw, x: int, y: int, text: str, size: int, bg: str, rtl: bool, max_width: int) -> None:
    f = font(size)
    while _width(text, f, rtl) > max_width - size * 2 and f.size > 16:
        f = font(int(f.size) - 2)
    w, h = int(_width(text, f, rtl)) + size * 2, int(size * 2.1)
    x0 = x - w if rtl else x
    d.rounded_rectangle((x0, y, x0 + w, y + h), h // 2, fill=bg)
    d.text((x0 + w // 2, y + h // 2), shape(text, rtl), font=f, fill=readable_on(bg), anchor="mm")


def compose(*, layout: str, size: tuple[int, int], language: str, headline: str, cta: str, brand_name: str,
            colors: dict[str, str], background: Image.Image | None) -> Image.Image:
    rtl = language == "ar"
    w, h = size
    m = round(min(w, h) * 0.07)
    start = round(min(w, h) * 0.082)
    small = round(min(w, h) * 0.034)
    primary, accent, paper = colors["primary"], colors["accent"], colors["background"]
    canvas = Image.new("RGB", size, _rgb(primary))
    edge = w - m if rtl else m
    anchor = "ra" if rtl else "la"
    brand = shape(brand_name, rtl)

    if layout == "overlay":
        if background is not None:
            canvas.paste(ImageOps.fit(background, size))
        shade = Image.new("L", (1, h))
        shade.putdata([int(225 * max(0.0, (y / h - 0.30) / 0.70) ** 0.75) for y in range(h)])
        dark = Image.new("RGB", size, tuple(int(c * 0.28) for c in _rgb(primary)))
        canvas.paste(dark, mask=shade.resize(size))
        d = ImageDraw.Draw(canvas)
        d.text((edge, round(h * 0.52)), brand, font=font(small), fill=_rgb(accent), anchor=anchor)
        y = _text(d, (m, round(h * 0.52) + small * 2, w - m, round(h * 0.82)), headline, start, "white", rtl)
        _pill(d, edge, min(y + small, h - m - round(small * 2.1)), cta, small, accent, rtl, w - 2 * m)
    elif layout == "split":
        wide = w > h * 1.2
        pic = (w // 2, h) if wide else (w, round(h * 0.55))
        pic_at = ((0, 0) if rtl else (w - pic[0], 0)) if wide else (0, 0)
        canvas.paste(ImageOps.fit(background, pic) if background is not None else
                     Image.new("RGB", pic, _rgb(accent)), pic_at)
        d = ImageDraw.Draw(canvas)
        x0, x1 = ((w // 2 + m, w - m) if rtl else (m, w // 2 - m)) if wide else (m, w - m)
        top = m if wide else pic[1] + m // 2
        ink = readable_on(primary)
        d.text((x1 if rtl else x0, top), brand, font=font(small), fill=ink, anchor=anchor)
        y = _text(d, (x0, top + small * 2, x1, h - m - small * 4), headline, start, ink, rtl)
        _pill(d, x1 if rtl else x0, min(y + round(small * 1.4), h - m - round(small * 2.1)), cta, small, accent, rtl, x1 - x0)
    elif layout == "card":
        canvas.paste(_rgb(paper), (0, 0, w, h))
        d = ImageDraw.Draw(canvas)
        ink = _rgb(colors["text"])
        wide = w > h * 1.2
        pic = (round(w * 0.42), h - 2 * m) if wide else (w - 2 * m, round(h * 0.46))
        at = ((m if rtl else w - m - pic[0]), m) if wide else (m, m)
        mask = Image.new("L", pic, 0)
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, pic[0], pic[1]), m // 2, fill=255)
        canvas.paste(ImageOps.fit(background, pic) if background is not None else Image.new("RGB", pic, _rgb(primary)),
                     at, mask)
        x0, x1 = ((at[0] + pic[0] + m, w - m) if rtl else (m, at[0] - m)) if wide else (m, w - m)
        top = m if wide else at[1] + pic[1] + m // 2
        y = _text(d, (x0, top, x1, h - m - small * 7), headline, start, ink, rtl)
        d.rectangle((x1 - m, y + small, x1, y + small + 6) if rtl else
                    (x0, y + small, x0 + m, y + small + 6), fill=_rgb(accent))
        _pill(d, x1 if rtl else x0, y + small * 2 + 6, cta, small, primary, rtl, x1 - x0)
        d.text((x1 if rtl else x0, h - m), brand, font=font(small), fill=_rgb(primary), anchor="rs" if rtl else "ls")
    else:
        raise ValueError(f"unknown layout {layout!r}")
    if background is not None:
        stamp(canvas, language)
    return canvas


def stamp(image: Image.Image, language: str = "en") -> None:
    """Visible 'AI-generated image' label, top-left corner."""
    d = ImageDraw.Draw(image, "RGBA")
    size = max(14, round(min(image.size) * 0.021))
    text = shape(AI_LABEL[language], language == "ar")
    f = font(size)
    w = int(f.getlength(text))
    pad = size // 2
    d.rounded_rectangle((pad, pad, pad * 3 + w, pad + size * 2), pad, fill=(0, 0, 0, 150))
    d.text((pad * 2, pad + size), text, font=f, fill=(255, 255, 255, 255), anchor="lm")
