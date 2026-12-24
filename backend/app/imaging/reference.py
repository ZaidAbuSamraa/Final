"""Uploaded reference images are untrusted files: checked, decoded, downscaled and re-encoded without metadata."""
from __future__ import annotations

import io
import warnings
from pathlib import Path

from PIL import Image, ImageOps, UnidentifiedImageError

from . import save_jpeg

ALLOWED_FORMATS = ("JPEG", "PNG", "WEBP")
MAX_PIXELS = 40_000_000
MAX_SIDE = 1024  # enough for the vision model, and keeps image tokens low


class ImageRejected(ValueError):
    pass


def store_reference(data: bytes, dest: Path, max_bytes: int) -> dict:
    if not data:
        raise ImageRejected("the file is empty")
    if len(data) > max_bytes:
        raise ImageRejected(f"the file is larger than {max_bytes // 1_000_000} MB")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            image = Image.open(io.BytesIO(data), formats=ALLOWED_FORMATS)
            if image.width * image.height > MAX_PIXELS:
                raise ImageRejected("the image has too many pixels")
            image.load()
    except ImageRejected:
        raise
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError, Image.DecompressionBombWarning,
            Image.DecompressionBombError) as exc:
        raise ImageRejected("not a valid JPEG, PNG or WebP image") from exc
    if min(image.size) < 64:
        raise ImageRejected("the image is too small (minimum 64 pixels per side)")
    image = ImageOps.exif_transpose(image)
    if image.mode in ("RGBA", "LA", "P"):  # transparent areas become white, not black
        rgba = image.convert("RGBA")
        image = Image.alpha_composite(Image.new("RGBA", rgba.size, "white"), rgba)
    image.thumbnail((MAX_SIDE, MAX_SIDE))
    return save_jpeg(image, dest, quality=88)
