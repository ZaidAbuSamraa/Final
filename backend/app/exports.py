"""Campaign export: JSON, Markdown, CSV (content plan) and a ZIP with the images and their metadata.

scope=approved exports only what a person approved. scope=all is for internal review and is marked DRAFT everywhere.
"""
from __future__ import annotations

import csv
import io
import json
import re
import zipfile
from pathlib import Path
from typing import Any

from .models import Asset, Campaign, ContentItem, utcnow
from .services import iso, rendered

KIND_TITLE = {"headlines": "Headlines", "description": "Product description", "ctas": "Calls to action",
              "caption": "Caption", "plan_day": "Day"}
LANG = {"ar": "Arabic", "en": "English", "both": "Arabic + English"}


def _items(c: Campaign, scope: str) -> list[ContentItem]:
    return [i for i in c.items if scope == "all" or i.status == "approved"]


def _assets(c: Campaign, scope: str) -> list[Asset]:
    return [a for a in c.assets if a.kind != "reference" and a.status == "ready"
            and (a.approval == "approved" or (scope == "all" and a.approval != "rejected"))]


def _asset_name(a: Asset) -> str:
    d = a.details
    parts = [a.kind, d.get("platform"), d.get("language"), d.get("variant"), a.id[:6]]
    return "visuals/" + "-".join(str(p) for p in parts if p) + ".jpg"


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:50] or "campaign"


def to_json(c: Campaign, scope: str) -> dict[str, Any]:
    final = scope == "approved" and c.status == "approved"
    return {
        "schema": "grids.marketing-campaign/v1",
        "label": "APPROVED" if final else ("APPROVED ITEMS ONLY" if scope == "approved" else "DRAFT - NOT APPROVED"),
        "exported_at": iso(utcnow()), "campaign_id": c.id, "title": c.title, "status": c.status,
        "approved_by": c.approved_by, "approved_at": iso(c.approved_at),
        "brand": {"name": c.brand.name, "name_ar": c.brand.name_ar}, "brief": c.brief,
        "content": [{"key": i.key, "kind": i.kind, "language": i.language, "platform": i.platform, "status": i.status,
                     "version": i.current_version, "source": i.current.source, "approved_by": i.reviewed_by if i.status == "approved" else None,
                     "review_note": i.review_note, "body": i.current.body,
                     "rendered": rendered(i.kind, i.language, i.platform, i.current.body)} for i in _items(c, scope)],
        "assets": [{"file": _asset_name(a), "kind": a.kind, "ai_generated": a.ai_generated, "approval": a.approval,
                    "width": a.width, "height": a.height, "sha256": a.sha256,
                    **{k: v for k, v in a.details.items() if k != "background_file"}} for a in _assets(c, scope)],
    }


def to_markdown(c: Campaign, scope: str) -> str:
    data = to_json(c, scope)
    out = [f"# {c.title}", "", f"**{data['label']}** · {c.brand.name} / {c.brand.name_ar} · {c.brief['product_name']}", ""]
    if not data["content"]:
        out.append("_No approved content yet._")
    for item in data["content"]:
        title = KIND_TITLE[item["kind"]]
        if item["kind"] == "plan_day":
            b = item["body"]
            out += [f"## Day {b['day']} · {b['platform']} · {b['format']} · {b['slot']}", "", f"Goal: {b['goal']}  ",
                    f"Visual: {b['visual_idea']}", ""]
            for lang, text in item["rendered"].items():
                out += [f"**{LANG[lang]}: {b[lang]['theme']}**", "", text, ""]
            continue
        out += [f"## {title} · {LANG[item['language']]}" + (f" · {item['platform']}" if item["platform"] else ""), ""]
        if item["kind"] in ("headlines", "ctas"):
            out += [*(f"- {v}" for v in item["body"]["variants"]), ""]
        elif item["kind"] == "description":
            out += [f"**Short:** {item['body']['short']}", "", item["body"]["long"], ""]
        else:
            out += [*item["rendered"].values(), ""]
    if data["assets"]:
        out += ["## Visual assets", ""]
        out += [f"- `{a['file']}` ({a['width']}×{a['height']}): " + ("**AI-generated.** " if a["ai_generated"] else "")
                + a.get("note", "") for a in data["assets"]]
    return "\n".join(out).rstrip() + "\n"


def _cell(value: Any) -> str:
    """Spreadsheet programs run cells that start with = + - @ as formulas; a leading apostrophe makes them text."""
    text = "" if value is None else str(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


def plan_csv(c: Campaign, scope: str) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\r\n")
    w.writerow(["day", "platform", "format", "slot", "goal", "visual_idea", "theme_ar", "post_ar", "theme_en", "post_en", "status"])
    for i in _items(c, scope):
        if i.kind != "plan_day":
            continue
        b, text = i.current.body, rendered(i.kind, i.language, i.platform, i.current.body)
        w.writerow(map(_cell, [b["day"], b["platform"], b["format"], b["slot"], b["goal"], b["visual_idea"],
                               (b.get("ar") or {}).get("theme"), text.get("ar"), (b.get("en") or {}).get("theme"),
                               text.get("en"), i.status]))
    return ("\ufeff" + buf.getvalue()).encode("utf-8")  # BOM: Excel then reads the Arabic correctly


def to_zip(c: Campaign, scope: str, media_dir: Path) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("campaign.json", json.dumps(to_json(c, scope), ensure_ascii=False, indent=2))
        z.writestr("campaign.md", to_markdown(c, scope))
        z.writestr("content_plan.csv", plan_csv(c, scope))
        for a in _assets(c, scope):
            path = media_dir / a.filename
            if path.exists():
                z.write(path, _asset_name(a), compress_type=zipfile.ZIP_STORED)
    return buf.getvalue()
