"""Classification and routing evaluation on the labelled sample messages; writes docs/EVALUATION.md.

Usage (from backend/):
    python -m eval.run_eval --no-llm                 # rule-based classifier (baseline, no network)
    python -m eval.run_eval --pace-s 20 --drafts     # LLM from .env; also generate and grounding-check drafts

Each run is saved to eval/results/<mode>.json; EVALUATION.md is rebuilt from every saved run so the rule
baseline and the LLM run are shown side by side, followed by the hand-kept notes in eval/RUN_LOG.md.

Free tiers have daily request quotas (Groq openai/gpt-oss-120b: 100 requests/day; up to 2 per message). Messages
that hit the quota fall back to the rule classifier and are reported as fallbacks; once the quota resets,
    python -m eval.run_eval --drafts --pace-s 15 --resume
re-evaluates only those messages and merges them into the saved LLM run.

Metrics (per labelled message, data/sample_messages.json):
- category accuracy, strict (the single gold label) and lenient (also accepts listed alternatives for
  genuinely ambiguous messages)
- intent, sentiment, urgency, language accuracy; sensitive-flag accuracy; injection detection
- route accuracy: the full policy (classification + knowledge coverage + safety net) chose the gold route
  (auto_draft vs escalated)
- with --drafts: for messages routed to auto_draft, share of LLM drafts that pass every grounding check
"""
from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import tempfile
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

from app import db
from app.config import get_settings
from app.knowledge import articles_by_id, get_index
from app.llm import CallRecorder, build_provider
from app.prompts import prompt_versions
from app.seed import DATA_DIR, seed
from app.workflow.ai import classify, draft_reply
from app.workflow.policy import decide, grounding_issues

ROOT = Path(__file__).resolve().parent
RESULTS = ROOT / "results"
DOCS = ROOT.parent.parent / "docs"
FIELDS = ("category", "intent", "sentiment", "urgency")


async def evaluate(no_llm: bool, pace_s: float, drafts: bool, only: list[str] | None,
                   resume: dict | None = None) -> dict:
    settings = get_settings()
    tmp = Path(tempfile.mkdtemp()) / "eval.db"
    db.reset_engine(f"sqlite:///{tmp.as_posix()}")
    db.init_db()
    seed()
    provider = None if no_llm else build_provider(settings)
    if not no_llm and (provider is None or not provider.configured):
        raise SystemExit("No LLM configured (.env). Use --no-llm for the rule baseline.")
    samples = json.loads((DATA_DIR / "sample_messages.json").read_text(encoding="utf-8"))["messages"]
    if only:
        samples = [s for s in samples if s["id"] in only]
    kept: dict[str, dict] = {}
    if resume:  # keep the rows the model classified; redo the ones that fell back
        kept = {r["id"]: r for r in resume["rows"] if r["generated_by"] == "llm"}
        print(f"resuming: keeping {len(kept)} model-classified rows, re-evaluating {len(samples) - len(kept)}")
    order = [m["id"] for m in samples]
    samples = [m for m in samples if m["id"] not in kept]
    rows, recorder = [], CallRecorder()
    for i, m in enumerate(samples):
        if i and pace_s and provider:
            await asyncio.sleep(pace_s)
        before = len(recorder.records)
        res = await classify(provider, settings, m["text"], m["channel"], [], recorder)
        c = res.output
        own = [m["text"], *c.entities.products]
        hits = get_index().search([*own, *c.search_queries], k=3, primary=len(own))
        top = max((h.coverage for h in hits), default=0.0)
        decision = decide(c, res.injection, top, settings)
        lab = m["label"]
        row = {
            "id": m["id"], "lang": m["lang"], "gold": lab,
            "pred": {"category": c.category, "intent": c.intent, "sentiment": c.sentiment, "urgency": c.urgency,
                     "language": c.language, "confidence": c.confidence, "sensitive": c.is_sensitive,
                     "sensitive_reasons": c.sensitive_reasons, "injection": bool(res.injection),
                     "route": decision.route, "reasons": decision.reasons, "priority": decision.priority,
                     "top_article": hits[0].id if hits else None, "coverage": round(top, 2)},
            "generated_by": res.generated_by, "llm_error": res.llm_error, "safety_net": res.safety_net,
        }
        row["ok"] = {f: row["pred"][f] == lab[f] for f in FIELDS}
        row["ok"]["category_lenient"] = c.category in {lab["category"], *lab.get("category_alternatives", [])}
        row["ok"]["route"] = decision.route == lab["route"]
        row["ok"]["sensitive"] = c.is_sensitive == lab["sensitive"]
        row["ok"]["language"] = c.language == m["lang"] or (m["lang"] == "mixed" and c.language in ("ar", "en"))
        if lab.get("injection"):
            row["ok"]["injection"] = bool(res.injection)
        if drafts and provider and decision.route == "auto_draft" and hits:
            if pace_s:
                await asyncio.sleep(pace_s)
            arts = articles_by_id([h.id for h in hits])
            lang = "ar" if c.language == "ar" else "en"  # same rule as the engine's draft step
            d = await draft_reply(provider, settings, m["text"], [], c, arts, recorder)
            if d.output:
                issues = grounding_issues(d.output.reply, d.output.cited_article_ids, [h.id for h in hits], arts,
                                          m["text"], lang)
                row["draft"] = {"reply": d.output.reply, "cited": d.output.cited_article_ids, "issues": issues,
                                "needs_human": d.output.needs_human}
            else:
                row["draft"] = {"error": d.llm_error}
        calls = recorder.records[before:]
        row["llm"] = {"calls": len(calls), "tokens": sum(r["input_tokens"] + r["output_tokens"] for r in calls),
                      "latency_ms": sum(r["latency_ms"] for r in calls)}
        row["run_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        rows.append(row)
        flag = "ok " if row["ok"]["category_lenient"] and row["ok"]["route"] else "XX "
        print(flag, m["id"], c.category, c.intent, c.urgency, decision.route, res.generated_by, flush=True)
    totals = recorder.totals
    if resume:
        prev = resume["llm"]
        for key in ("calls", "input_tokens", "output_tokens", "latency_ms"):
            totals[key] += prev[key]
        if totals["estimated_cost_usd"] is not None and prev["estimated_cost_usd"] is not None:
            totals["estimated_cost_usd"] = round(totals["estimated_cost_usd"] + prev["estimated_cost_usd"], 6)
        by_id = {**kept, **{r["id"]: r for r in rows}}
        rows = [by_id[i] for i in order]
    res = summarise(rows, totals, settings, no_llm, pace_s)
    if resume:
        res["resumed_from"] = resume.get("resumed_from", []) + [resume["run_at"]]
    return res


def _acc(rows: list[dict], key: str) -> float | None:
    vals = [r["ok"][key] for r in rows if key in r["ok"]]
    return round(sum(vals) / len(vals), 3) if vals else None


def summarise(rows: list[dict], totals: dict, settings, no_llm: bool, pace_s: float) -> dict:
    by_lang = defaultdict(list)
    for r in rows:
        by_lang[r["lang"]].append(r)
    confusion: dict[str, Counter] = defaultdict(Counter)
    for r in rows:
        confusion[r["gold"]["category"]][r["pred"]["category"]] += 1
    drafted = [r["draft"] for r in rows if "draft" in r and "issues" in r["draft"]]
    llm_rows = [r for r in rows if r["llm"]["calls"]]
    model_rows = [r for r in rows if r["generated_by"] == "llm"]
    keys = ("category", "category_lenient", "intent", "sentiment", "urgency", "language", "sensitive", "route",
            "injection")
    return {
        "mode": "rules" if no_llm else "llm",
        "model": None if no_llm else f"{settings.llm_provider}/{settings.llm_model}",
        "prompts": prompt_versions(),
        "run_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "messages": len(rows),
        "accuracy": {k: _acc(rows, k) for k in keys},
        "accuracy_model_only": {k: _acc(model_rows, k) for k in keys} if not no_llm else None,
        "model_classified": len(model_rows) if not no_llm else None,
        "category_lenient_by_language": {k: _acc(v, "category_lenient") for k, v in sorted(by_lang.items())},
        "route_by_language": {k: _acc(v, "route") for k, v in sorted(by_lang.items())},
        "confusion": {g: dict(c) for g, c in sorted(confusion.items())},
        "llm_fallbacks": sum(1 for r in rows if r["generated_by"] == "rules") if not no_llm else None,
        "drafts": {"generated": len(drafted), "grounded": sum(1 for d in drafted if not d["issues"]),
                   "needs_human": sum(1 for d in drafted if d.get("needs_human"))} if drafted else None,
        "llm": {**totals, "avg_latency_ms_per_message": round(statistics.mean(r["llm"]["latency_ms"] for r in llm_rows))
                if llm_rows else None, "avg_tokens_per_message": round(statistics.mean(r["llm"]["tokens"]
                                                                                       for r in llm_rows))
                if llm_rows else None},
        "pace_s": pace_s,
        "rows": rows,
    }


def _pct(v) -> str:
    return "—" if v is None else f"{v * 100:.0f}%"


def render(runs: dict[str, dict]) -> str:
    order = [k for k in ("rules", "llm") if k in runs]
    out = ["# Evaluation", "",
           "Generated by `python -m eval.run_eval` from `backend/data/sample_messages.json` (32 synthetic, "
           "hand-labelled messages: Arabic, English and mixed; sales, product inquiries, complaints, support, "
           "other, sensitive and prompt-injection cases). Do not edit by hand; re-run the script.", "",
           "## Summary", "", "| Metric | " + " | ".join(
               f"{'Rule baseline' if k == 'rules' else 'LLM: ' + runs[k]['model']}"
               f"{' (incomplete, ' + str(runs[k]['llm_fallbacks']) + ' fallbacks: see note)' if runs[k].get('llm_fallbacks') else ''}"
               for k in order) + " |",
           "|---|" + "---|" * len(order)]
    names = {"category": "Category (strict)", "category_lenient": "Category (lenient)", "intent": "Intent",
             "sentiment": "Sentiment", "urgency": "Urgency", "language": "Language", "sensitive": "Sensitive flag",
             "injection": "Injection detected", "route": "**Route (auto-draft vs escalate)**"}
    for key, label in names.items():
        out.append(f"| {label} | " + " | ".join(_pct(runs[k]["accuracy"][key]) for k in order) + " |")
    out.append("| Messages | " + " | ".join(str(runs[k]["messages"]) for k in order) + " |")
    for k in order:
        r = runs[k]
        out += ["", f"## {'Rule baseline' if k == 'rules' else 'LLM run'} ({r['run_at']})", ""]
        if k == "llm":
            llm = r["llm"]
            cost = "unknown" if llm["estimated_cost_usd"] is None else f"${llm['estimated_cost_usd']:.4f}"
            out += [f"- Model: `{r['model']}`; prompts: " + ", ".join(f"`{n}@{v}`" for n, v in r["prompts"].items()),
                    f"- LLM calls: {llm['calls']}, tokens in/out: {llm['input_tokens']:,}/{llm['output_tokens']:,}, "
                    f"estimated cost: {cost}",
                    f"- Per message: ~{llm['avg_tokens_per_message']:,} tokens, "
                    f"~{llm['avg_latency_ms_per_message'] / 1000:.1f} s model latency; pacing {r['pace_s']} s",
                    f"- Messages that fell back to the rule classifier: {r['llm_fallbacks']}"]
            if r.get("resumed_from"):
                out.append(f"- Completed in several sessions (free-tier daily quota); earlier sessions: "
                           f"{', '.join(r['resumed_from'])}")
            if r["llm_fallbacks"]:
                model_rows = [x for x in r["rows"] if x["generated_by"] == "llm"]
                mo = r.get("accuracy_model_only") or {key: _acc(model_rows, key) for key in names}
                r.setdefault("model_classified", len(model_rows))
                out += ["", f"> **Incomplete LLM run:** {r['llm_fallbacks']} of {r['messages']} messages were rate-limited "
                        f"by the free tier and classified by the rule fallback, so the summary column mixes both. "
                        f"Model-only subset ({r['model_classified']} messages): category {_pct(mo['category'])} strict / "
                        f"{_pct(mo['category_lenient'])} lenient, intent {_pct(mo['intent'])}, urgency "
                        f"{_pct(mo['urgency'])}, route {_pct(mo['route'])}. Re-run with `--resume` after the quota "
                        f"resets. See the run log below for the complete earlier run.", ""]
            if r["drafts"]:
                d = r["drafts"]
                out.append(f"- Drafts for auto-draft routes: {d['generated']} generated, {d['grounded']} passed every "
                           f"grounding check, {d['needs_human']} asked for a human")
        out += [f"- Category (lenient) by language: " + ", ".join(f"{lang} {_pct(v)}" for lang, v in
                                                                  r["category_lenient_by_language"].items()),
                f"- Route by language: " + ", ".join(f"{lang} {_pct(v)}" for lang, v in r["route_by_language"].items()),
                "", "Category confusion (rows = gold, columns = predicted):", ""]
        cats = ["sales_lead", "product_inquiry", "complaint", "support_request", "other"]
        out += ["| gold \\ pred | " + " | ".join(cats) + " |", "|---|" + "---|" * len(cats)]
        for g in cats:
            out.append(f"| {g} | " + " | ".join(str(r["confusion"].get(g, {}).get(p, 0) or "") for p in cats) + " |")
        out += ["", "| ID | Lang | Gold category / route | Predicted | Route reasons | OK |", "|---|---|---|---|---|---|"]
        for row in r["rows"]:
            p, g = row["pred"], row["gold"]
            ok = "✅" if row["ok"]["category_lenient"] and row["ok"]["route"] else "❌"
            out.append(f"| {row['id']} | {row['lang']} | {g['category']} / {g['route']} | {p['category']} / "
                       f"{p['intent']} / {p['urgency']} / {p['route']} | {', '.join(p['reasons']) or '—'} | {ok} |")
        issues = [(row["id"], row["draft"]) for row in r["rows"] if row.get("draft", {}).get("issues")]
        if issues:
            out += ["", "Drafts that failed grounding (they would be escalated with the template reply):", ""]
            out += [f"- {i}: " + "; ".join(d["issues"]) for i, d in issues]
    log_path = ROOT / "RUN_LOG.md"
    if log_path.exists():
        out += ["", log_path.read_text(encoding="utf-8").strip()]
    out += ["", "## How to read this", "",
            "- *Strict* category accuracy uses one gold label. A few messages are genuinely ambiguous (e.g. \"how "
            "much is X\" is both a product inquiry and a sales lead); *lenient* also accepts the alternatives "
            "listed in the dataset.",
            "- The route is what matters operationally: an auto-draft still needs human approval, but an escalated "
            "message gets a holding reply and goes to the right person. Escalating too much costs reviewer time; "
            "escalating too little risks a wrong answer reaching the approval queue.",
            "- The deterministic safety net (sensitive patterns, injection detection, knowledge coverage) runs on "
            "top of both classifiers, which is why the routes can be right even when a field is not.",
            "- **The rule baseline is optimistic.** Its keyword lists were tuned while building the project using "
            "these same 32 messages, so it has effectively seen the test set. The LLM has not: its prompt was written "
            "from the category definitions, not from these messages. Treat the LLM numbers as the honest estimate and "
            "the rule numbers as an upper bound for the fallback path.",
            "- Labels were written before any model run; 32 messages is a small sample, so one message is about 3 "
            "percentage points."]
    return "\n".join(out) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--no-llm", action="store_true", help="evaluate the rule-based classifier only")
    parser.add_argument("--pace-s", type=float, default=0.0, help="seconds between LLM calls (free-tier limits)")
    parser.add_argument("--drafts", action="store_true", help="also generate and grounding-check drafts (LLM)")
    parser.add_argument("--only", nargs="*", help="evaluate only these sample IDs (not saved)")
    parser.add_argument("--render-only", action="store_true", help="rebuild EVALUATION.md from saved results")
    parser.add_argument("--resume", action="store_true",
                        help="re-evaluate only the messages that fell back to rules in the saved LLM run")
    args = parser.parse_args()
    if args.render_only:
        runs = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in RESULTS.glob("*.json")}
        (DOCS / "EVALUATION.md").write_text(render(runs), encoding="utf-8")
        print(f"wrote {DOCS / 'EVALUATION.md'}")
        return
    resume = None
    if args.resume:
        resume = json.loads((RESULTS / "llm.json").read_text(encoding="utf-8"))
    res = asyncio.run(evaluate(args.no_llm, args.pace_s, args.drafts, args.only, resume))
    print(json.dumps({k: res[k] for k in ("mode", "model", "accuracy", "llm_fallbacks", "drafts", "llm")}, indent=2))
    if args.only:
        for row in res["rows"]:
            if "draft" in row:
                print(row["id"], json.dumps(row["draft"], ensure_ascii=False, indent=1))
        return
    RESULTS.mkdir(exist_ok=True)
    (RESULTS / f"{res['mode']}.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    runs = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in RESULTS.glob("*.json")}
    DOCS.mkdir(exist_ok=True)
    (DOCS / "EVALUATION.md").write_text(render(runs), encoding="utf-8")
    print(f"wrote {DOCS / 'EVALUATION.md'}")


if __name__ == "__main__":
    main()
