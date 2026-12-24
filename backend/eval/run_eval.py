"""Evaluate real campaigns and write docs/EVALUATION.md.

    python -m eval.run_eval --snapshot   # save the two newest sample campaigns of the local database to eval/results/
    python -m eval.run_eval              # rebuild the report from the saved snapshots (no model calls)

The report joins three independent sources: the deterministic checks, the cross-model review stored with every version,
and `manual_review.json`, a person-readable checklist review of individual outputs. A manual verdict belongs to the exact
text it was given for: if the text changed since, the report says so instead of reusing the verdict.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

from app.checks import blocking, check_item
from app.schemas import CHECKLIST, CampaignBrief
from app.textutil import arabic_readability, normalize

CHECKLIST_KEYS = tuple(CHECKLIST)
HERE = Path(__file__).parent
RESULTS = HERE / "results"
REPORT = HERE.parent.parent / "docs" / "EVALUATION.md"
# What scripts/make_samples.py really draws.
VISION_TRUTH = {
    "olive-oil": {"text": ["ZAYTOUN", "VALLEY", "زيت زيتون بكر ممتاز", "500 ml"], "colors": [["green"], ["beige", "cream", "tan", "ivory"]]},
    "clinic-app": {"text": ["Rafeeq Desk", "Monday", "Booked", "Free slot"], "colors": [["teal", "blue", "green"], ["orange"]]},
}


def fingerprint(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:12]


def snapshot() -> None:
    from sqlalchemy import select

    from app import db
    from app.models import Campaign
    from app.services import campaign_detail

    RESULTS.mkdir(exist_ok=True)
    with db.SessionLocal() as s:
        for sample in json.loads((HERE.parent / "data" / "sample_briefs.json").read_text(encoding="utf-8")):
            c = s.scalars(select(Campaign).where(Campaign.title == sample["brief"]["title"], Campaign.status.in_(("in_review", "approved")))
                          .order_by(Campaign.created_at.desc())).first()
            if c is None:
                print(f"{sample['key']}: no finished campaign, skipped")
                continue
            data = json.loads(json.dumps(campaign_detail(s, c), default=str))
            data["sample_key"] = sample["key"]
            (RESULTS / f"{sample['key']}.json").write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")
            print(f"{sample['key']}: saved {c.id} ({c.status})")


def version(item: dict[str, Any], number: int) -> dict[str, Any]:
    return next(v for v in item["versions"] if v["version"] == number)


def text_of(item: dict[str, Any], v: dict[str, Any]) -> str:
    return "\n\n".join(v["rendered"][lang] for lang in ("ar", "en") if v["rendered"].get(lang))


def machine_version(item: dict[str, Any]) -> dict[str, Any]:
    """The last version written by the pipeline, before any person touched the item."""
    return max((v for v in item["versions"] if v["source"] in ("generated", "revised")), key=lambda v: v["version"])


def rule_blocks(item: dict[str, Any], v: dict[str, Any], c: dict[str, Any]) -> list[dict[str, Any]]:
    from types import SimpleNamespace

    from app.pipeline import tone_guides

    return blocking(check_item(item["kind"], item["language"], item["platform"], v["body"], CampaignBrief.model_validate(c["brief"]),
                               SimpleNamespace(**c["brand"]), tone_guides(c["analysis"])))


def analyse(c: dict[str, Any]) -> dict[str, Any]:
    items = c["items_detail"]
    first, final = [version(i, 1) for i in items], [machine_version(i) for i in items]
    arabic = [arabic_readability(v["rendered"]["ar"], set()) for v in final if v["rendered"].get("ar")]
    return {
        "items": len(items),
        "first_clean": sum(not blocking(v["issues"]) for v in first),
        "final_clean": sum(not blocking(v["issues"]) for v in final),
        "final_rule_blocks": sum(len(rule_blocks(i, v, c)) for i, v in zip(items, final)),
        "first_issues": Counter(f"{x['source']}: {x['code']}" for v in first for x in blocking(v["issues"])),
        "revised": sum(v["version"] > 1 for v in final),
        "scores": {k: [v["scores"][k] for v in final if v["scores"]] for k in CHECKLIST_KEYS},
        "arabic_sentence_words": round(sum(a["avg_sentence_words"] for a in arabic) / max(1, len(arabic)), 1),
    }


def vision_rows(c: dict[str, Any]) -> list[tuple[str, str, bool]]:
    truth, rows = VISION_TRUTH[c["sample_key"]], []
    seen = next((a["attributes"] for a in c["assets"] if a["kind"] == "reference" and a["attributes"]), None)
    if seen is None:
        return rows
    printed, colors = normalize(" ".join(seen["visible_text"])), " ".join(seen["colors"]).lower()
    rows += [("printed text", t, normalize(t) in printed) for t in truth["text"]]
    rows += [("colour", options[0], any(o in colors for o in options)) for options in truth["colors"]]
    return rows


def report(campaigns: list[dict[str, Any]], manual: dict[str, Any]) -> str:
    out = ["# Evaluation", "",
           "Generated by `python -m eval.run_eval` from the saved snapshots in `backend/eval/results/`. All content comes from real",
           "model calls. The two brands are fictional and the reference images are drawn by `scripts/make_samples.py`.", ""]
    a = {c["sample_key"]: analyse(c) for c in campaigns}

    out += ["## 1. Automatic results", "", "| | " + " | ".join(c["title"] for c in campaigns) + " |", "|---|" + "---|" * len(campaigns)]
    line = lambda label, f: out.append(f"| {label} | " + " | ".join(str(f(c, a[c["sample_key"]])) for c in campaigns) + " |")  # noqa: E731
    line("Brand", lambda c, r: c["brand"]["name"])
    line("Platforms", lambda c, r: ", ".join(c["platforms"]))
    line("Content items", lambda c, r: r["items"])
    line("First drafts without a blocking issue", lambda c, r: f"{r['first_clean']}/{r['items']}")
    line("Items rewritten by the revision stage", lambda c, r: r["revised"])
    line("Without a blocking issue after revision", lambda c, r: f"{r['final_clean']}/{r['items']}")
    line("Rule violations left (re-checked now)", lambda c, r: r["final_rule_blocks"])
    for k in CHECKLIST_KEYS:
        line(f"AI review, average {k.replace('_', ' ')} (of 5)", lambda c, r, k=k: round(sum(r["scores"][k]) / max(1, len(r["scores"][k])), 2))
    line("Words per Arabic sentence (average)", lambda c, r: r["arabic_sentence_words"])
    line("Successful model calls / failed / rate-limit waits",
         lambda c, r: f"{c['usage']['calls'] - c['usage']['failed'] - c['usage']['rate_limit_waits']} / {c['usage']['failed']} / {c['usage']['rate_limit_waits']}")
    line("Tokens in / out", lambda c, r: f"{c['usage']['input_tokens']:,} / {c['usage']['output_tokens']:,}")
    line("Estimated cost at list price", lambda c, r: f"${c['usage']['estimated_cost_usd']:.4f}")
    out += ["", "Blocking issues found in the first drafts:", ""]
    for code, n in sum((r["first_issues"] for r in a.values()), Counter()).most_common():
        out.append(f"- `{code}`: {n}")

    rows = [(c["sample_key"], *r) for c in campaigns for r in vision_rows(c)]
    hits = sum(r[3] for r in rows)
    out += ["", "## 2. Image understanding", "", f"The reference images are drawn in code, so their content is known. The vision model reported "
            f"**{hits} of {len(rows)}** expected details.", "", "| Image | Detail | Expected | Reported |", "|---|---|---|---|"]
    out += [f"| {k} | {kind} | {value} | {'yes' if ok else '**no**'} |" for k, kind, value, ok in rows]

    out += ["", "## 3. Checklist review of individual outputs", "", manual["note"], "", f"Reviewer: {manual['reviewer']}", ""]
    out += [f"- **{k.replace('_', ' ')}**: {v}" for k, v in CHECKLIST.items()]
    passed = total = 0
    failures: list[tuple[str, str, str, bool, int]] = []
    body: list[str] = []
    for r in manual["reviews"]:
        c = next((x for x in campaigns if x["sample_key"] == r["campaign"]), None)
        item = next((i for i in c["items_detail"] if i["key"] == r["key"]), None) if c else None
        if item is None:
            continue
        v = machine_version(item)
        text = text_of(item, v)
        stale = r["fingerprint"] != fingerprint(text)
        total += 1
        passed += not stale and all(r[k] for k in CHECKLIST_KEYS)
        if failed := [k.replace("_", " ") for k in CHECKLIST_KEYS if not r[k]]:
            failures.append((c["brand"]["name"], r["key"], ", ".join(failed), bool(rule_blocks(item, v, c)), min((v["scores"] or {"-": 0}).values())))
        marks = " | ".join("pass" if r[k] else "**fail**" for k in CHECKLIST_KEYS)
        body += ["", f"### {total}. {c['brand']['name']}: `{r['key']}` (version {v['version']})", "",
                 "\n".join("> " + x + ("  " if x else "") for x in text.split("\n")), "", "| accuracy | relevance | brand tone | format |", "|---|---|---|---|",
                 f"| {marks} |" if not stale else "| the text changed after this review | | | |", "", f"{r['comment']}"]
    out += ["", f"**{passed} of {total}** reviewed outputs pass all four points as the pipeline wrote them.", "",
            "### What the automatic review missed", "",
            f"The pipeline had marked all {total} outputs as free of blocking issues. The {len(failures)} outputs below failed this reading. "
            f"The rules were then extended; **{sum(f[3] for f in failures)} of {len(failures)}** are now blocked in code. "
            "They were written after seeing these texts, so this is not a measure for new campaigns. The others need a person: "
            "this is why no text can be exported as approved without one.", "",
            "| Output | Fails on | AI reviewer's lowest score | Blocked by today's rules |", "|---|---|---|---|"]
    out += [f"| {brand}: `{key}` | {points} | {low}/5 | {'yes' if now else 'no'} |" for brand, key, points, now, low in failures]
    out += [*body, ""]
    return "\n".join(out)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--snapshot", action="store_true")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    if args.snapshot:
        snapshot()
    campaigns = [json.loads(p.read_text(encoding="utf-8")) for p in (RESULTS / f"{k}.json" for k in VISION_TRUTH) if p.exists()]
    manual_file = HERE / "manual_review.json"
    if not campaigns or not manual_file.exists():
        sys.exit("run a sample campaign with --snapshot and write manual_review.json first")
    REPORT.parent.mkdir(exist_ok=True)
    REPORT.write_text(report(campaigns, json.loads(manual_file.read_text(encoding="utf-8"))), encoding="utf-8", newline="\n")
    print(f"wrote {REPORT}")


if __name__ == "__main__":
    main()
