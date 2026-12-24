"""Images: safe uploads (reference), the image-generation model (generate) and composed ads (creative)."""
from __future__ import annotations

import hashlib
import io
from pathlib import Path

from PIL import Image

AI_LABEL = {"en": "AI-generated image", "ar": "صورة مولّدة بالذكاء الاصطناعي"}
_SOURCE_TYPE = "http://cv.iptc.org/newscodes/digitalsourcetype/"


def provenance_xmp(source_type: str, description: str) -> bytes:
    """Machine-readable AI label (IPTC DigitalSourceType), the field platforms read to detect AI images."""
    safe = description.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")
    return (
        '<?xpacket begin="\ufeff" id="W5M0MpCehiHzreSzNTczkc9d"?><x:xmpmeta xmlns:x="adobe:ns:meta/">'
        '<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"><rdf:Description rdf:about="" '
        'xmlns:Iptc4xmpExt="http://iptc.org/std/Iptc4xmpExt/2008-02-29/" xmlns:dc="http://purl.org/dc/elements/1.1/" '
        f'Iptc4xmpExt:DigitalSourceType="{_SOURCE_TYPE}{source_type}">'
        f'<dc:description><rdf:Alt><rdf:li xml:lang="x-default">{safe}</rdf:li></rdf:Alt></dc:description>'
        '</rdf:Description></rdf:RDF></x:xmpmeta><?xpacket end="w"?>'
    ).encode("utf-8")


def save_jpeg(image: Image.Image, path: Path, *, xmp: bytes | None = None, quality: int = 92) -> dict:
    """Write a JPEG without any inherited metadata and return the asset's technical metadata."""
    path.parent.mkdir(parents=True, exist_ok=True)
    buf = io.BytesIO()
    kwargs = {"xmp": xmp} if xmp else {}
    clean = Image.new("RGB", image.size)  # a fresh image carries no EXIF/GPS from the source
    clean.paste(image.convert("RGB"))
    clean.save(buf, "JPEG", quality=quality, optimize=True, **kwargs)
    data = buf.getvalue()
    path.write_bytes(data)
    return {"filename": path.name, "media_type": "image/jpeg", "width": image.width, "height": image.height,
            "size_bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
