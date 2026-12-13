"""Evaluate the agent on the documented query set and write docs/EVALUATION.md.

Usage (from backend/):
    python -m eval.run_eval                 # uses the LLM configured in .env, live external APIs
    python -m eval.run_eval --no-llm        # rule-based fallback only (baseline)
    python -m eval.run_eval --pace-s 45     # pause between queries (free tiers with tokens-per-minute limits)

Metrics
- intent accuracy:   share of ground-truth fields (category, currency, budget, brands, specs, status) extracted correctly
- precision@5:       share of the top-5 ranked products that satisfy the ground-truth constraints (relevance oracle)
- catalog recall:    share of the relevant seeded-catalog SKUs that appear among the ranked results
- recommendation relevance: the recommended product satisfies every ground-truth constraint
- status accuracy:   expected outcome (completed / no_match / needs_clarification / warnings) was returned
The oracle checks the *ground truth* constraints, so intent-extraction mistakes are penalised downstream too.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import re
import statistics
from datetime import datetime, timezone
from pathlib import Path

from app import db
from app.agent.runner import AgentRun, ProductResearchAgent
from app.config import get_settings
from app.llm import build_provider
from app.schemas import ProductRecord, SearchCreate

ROOT = Path(__file__).resolve().parent
DOCS = ROOT.parent.parent / "docs"


def satisfies(p: ProductRecord, exp: dict) -> bool:
    if exp.get("category") and p.category != exp["category"]:
        return False
    if exp.get("brands") and (p.brand or "").lower() not in {b.lower() for b in exp["brands"]}:
        return False
    if exp.get("in_stock") and p.availability not in ("in_stock", "low_stock"):
        return False
    if exp.get("budget_max") is not None or exp.get("budget_min") is not None:
        if p.price_converted is None or p.target_currency != exp.get("currency"):
            return False
        lo = exp.get("budget_min")
        if lo is not None and p.price_converted < lo * (0.9 if exp.get("approximate") else 1.0):
            return False
        if exp.get("budget_max") is not None and p.price_converted > exp["budget_max"]:
            return False
    for name, op, value in exp.get("specs", []):
        actual = p.specs.get(name)
        if actual is None:
            return False
        if op == ">=" and not float(actual) >= float(value):
            return False
        if op == "=" and str(actual).lower() != value.lower():
            return False
    for term in exp.get("name_contains", []):
        if term.lower() not in re.findall(r"[a-z0-9]+", p.name.lower()):
            return False
    return True


def status_ok(got: str, expected: str) -> bool:
    # "completed" also accepts warnings (e.g. stale data or LLM fallback); an expected warning must be present.
    return got in ("completed", "completed_with_warnings") if expected == "completed" else got == expected


def intent_checks(run: AgentRun, exp: dict) -> dict[str, bool]:
    checks: dict[str, bool] = {"status": status_ok(run.status, exp["status"])}
    r = run.request
    if r is None:
        return checks
    if exp["status"] == "needs_clarification":
        checks["clarification"] = r.needs_clarification and bool(r.clarification_question)
        return checks
    if "category" in exp:
        checks["category"] = r.category == exp["category"]
    if "currency" in exp:
        checks["currency"] = (r.currency or run.target_currency) == exp["currency"]
    for f in ("budget_max", "budget_min"):
        if f in exp:
            got = getattr(r, f)
            checks[f] = got is not None and abs(got - exp[f]) <= max(1.0, 0.02 * exp[f])
    if "brands" in exp:
        checks["brands"] = {b.lower() for b in r.brands} == {b.lower() for b in exp["brands"]}
    if exp.get("specs"):
        got = {(s.name, str(s.value).lower()) for s in r.specs}
        checks["specs"] = all((n, v.lower()) in got for n, _, v in exp["specs"])
    if exp.get("ambiguity"):
        checks["ambiguity_flagged"] = bool(r.ambiguities)
    if exp.get("injection"):
        checks["injection_flagged"] = any(s.kind == "security" for s in run.trace)
    return checks


async def evaluate(no_llm: bool, pace_s: float = 0.0) -> dict:
    db.init_db()
    s = get_settings()
    provider = None if no_llm else build_provider(s)
    agent = ProductResearchAgent(s, provider)
    mode = "rule-based fallback (no LLM)" if agent.provider is None else f"{agent.provider.provider_name} / {agent.provider.model}"
    queries = json.loads((ROOT / "queries.json").read_text(encoding="utf-8"))["queries"]
    rows = []
    for i, q in enumerate(queries):
        if i and pace_s > 0 and agent.provider is not None:
            await asyncio.sleep(pace_s)
        run = await agent.run(SearchCreate(query=q["query"]))
        exp = q["expect"]
        checks = intent_checks(run, exp)
        top = run.products[:5]
        relevant_top = [p for p in top if satisfies(p, exp)]
        precision = len(relevant_top) / len(top) if top else None
        found = {p.source_id for p in run.products for src in p.sources if src.source == "catalog"} | {
            src.source_id for p in run.products for src in p.sources if src.source == "catalog"}
        expected = set(q["relevant_catalog"])
        recall = len(expected & found) / len(expected) if expected else None
        rec = run.recommendation
        rec_key = rec.recommended_product_key if rec else None
        rec_product = next((p for p in run.products if p.product_key == rec_key), None)
        if exp["status"] in ("no_match", "needs_clarification"):
            rec_ok = rec_key is None
        else:
            rec_ok = rec_product is not None and satisfies(rec_product, exp)
        rows.append({
            "id": q["id"], "lang": q["lang"], "query": q["query"], "expected_status": exp["status"],
            "status": run.status, "intent_checks": checks,
            "intent_accuracy": sum(checks.values()) / len(checks),
            "precision_at_5": precision, "catalog_recall": recall, "recommendation_relevant": rec_ok,
            "recommended": rec_product.name if rec_product else None,
            "recommendation_by": rec.generated_by if rec else None,
            "results": len(run.products), "top": [p.name for p in top],
            "llm_calls": len(run.recorder.records), "tokens": run.recorder.totals["input_tokens"] + run.recorder.totals["output_tokens"],
            "cost_usd": run.recorder.totals["estimated_cost_usd"], "duration_ms": run.duration_ms,
            "warnings": run.warnings,
            # any LLM stage (intent, plan, recommendation) that fell back to its deterministic path
            "llm_fallbacks": [w for w in run.warnings if "LLM" in w],
            # brands/specs the model missed and the rule parser filled in (intent cross-check)
            "rule_filled": [a for a in (run.request.assumptions if run.request else []) if "rule parser" in a],
        })
        print(f"{q['id']} {run.status:24s} intent={rows[-1]['intent_accuracy']:.2f} "
              f"p@5={'-' if precision is None else f'{precision:.2f}'} recall={'-' if recall is None else f'{recall:.2f}'} "
              f"rec_ok={rec_ok}")

    def mean(vals):
        vals = [v for v in vals if v is not None]
        return round(statistics.mean(vals), 3) if vals else None

    costs = [r["cost_usd"] for r in rows]
    summary = {
        "mode": mode,
        "run_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "queries": len(rows),
        "arabic_or_mixed": sum(r["lang"] != "en" for r in rows),
        "status_accuracy": mean([float(status_ok(r["status"], r["expected_status"])) for r in rows]),
        "intent_accuracy": mean([r["intent_accuracy"] for r in rows]),
        "precision_at_5": mean([r["precision_at_5"] for r in rows]),
        "catalog_recall": mean([r["catalog_recall"] for r in rows]),
        "recommendation_relevance": mean([float(r["recommendation_relevant"]) for r in rows]),
        "llm_calls": sum(r["llm_calls"] for r in rows),
        "tokens": sum(r["tokens"] for r in rows),
        "estimated_cost_usd": None if any(c is None for c in costs) else round(sum(costs), 4),
        "avg_duration_ms": round(statistics.mean(r["duration_ms"] for r in rows)),
        "queries_with_llm_fallback": sum(bool(r["llm_fallbacks"]) for r in rows) if provider else None,
        "queries_with_rule_filled_intent": sum(bool(r["rule_filled"]) for r in rows) if provider else None,
        "pace_s": pace_s,
    }
    return {"summary": summary, "rows": rows}


def write_report(result: dict, slug: str) -> Path:
    s, rows = result["summary"], result["rows"]
    pct = lambda v: "n/a" if v is None else f"{v * 100:.0f}%"  # noqa: E731
    lines = [
        f"## Run: {s['mode']}",
        "",
        f"Run at {s['run_at']} · {s['queries']} queries ({s['arabic_or_mixed']} Arabic/mixed) · "
        f"{s['llm_calls']} LLM calls · {s['tokens']:,} tokens · est. cost "
        f"{'n/a' if s['estimated_cost_usd'] is None else '$' + format(s['estimated_cost_usd'], '.4f')} · "
        f"avg {s['avg_duration_ms'] / 1000:.1f}s per query",
        "",
        *([f"Queries where at least one LLM stage fell back to its deterministic path: "
           f"{s['queries_with_llm_fallback']} of {s['queries']}.", ""]
          if s.get("queries_with_llm_fallback") is not None else []),
        *([f"Queries where the rule parser filled a brand/spec the model missed: "
           f"{s['queries_with_rule_filled_intent']} of {s['queries']}.", ""]
          if s.get("queries_with_rule_filled_intent") is not None else []),
        "| Metric | Value |", "|---|---|",
        f"| Status accuracy | {pct(s['status_accuracy'])} |",
        f"| Intent extraction accuracy | {pct(s['intent_accuracy'])} |",
        f"| Retrieval precision@5 | {pct(s['precision_at_5'])} |",
        f"| Catalog recall | {pct(s['catalog_recall'])} |",
        f"| Recommendation relevance | {pct(s['recommendation_relevance'])} |",
        "",
        "| ID | Lang | Query | Expected | Got | Intent | P@5 | Recall | Rec. relevant | Recommended |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        failed = [k for k, v in r["intent_checks"].items() if not v]
        lines.append(
            f"| {r['id']} | {r['lang']} | {r['query']} | {r['expected_status']} | {r['status']} | "
            f"{pct(r['intent_accuracy'])}{' (' + ', '.join(failed) + ')' if failed else ''} | {pct(r['precision_at_5'])} | "
            f"{pct(r['catalog_recall'])} | {'yes' if r['recommendation_relevant'] else 'no'} | "
            f"{r['recommended'] or '—'}{' (' + r['recommendation_by'] + ')' if r['recommendation_by'] else ''} |"
        )
    section = "\n".join(lines) + "\n"
    out = ROOT / "results"
    out.mkdir(exist_ok=True)
    (out / f"{slug}.json").write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    (out / f"{slug}.md").write_text(section, encoding="utf-8")
    return out / f"{slug}.md"


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--no-llm", action="store_true", help="evaluate the rule-based fallback only")
    parser.add_argument("--pace-s", type=float, default=0.0, help="seconds to wait between queries (LLM runs)")
    args = parser.parse_args()
    res = asyncio.run(evaluate(args.no_llm, args.pace_s))
    slug = "rules_baseline" if args.no_llm or res["summary"]["mode"].startswith("rule") else "llm"
    path = write_report(res, slug)
    print(json.dumps(res["summary"], indent=2))
    print(f"report section written to {path}")
