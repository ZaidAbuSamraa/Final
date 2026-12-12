"""Manual smoke test: run the agent on a few queries and print a compact summary.

Usage:  python -m scripts.smoke "gaming laptop under $1000 with 16GB RAM" ["second query" ...]
"""
from __future__ import annotations

import asyncio
import sys

from app import db
from app.agent.runner import ProductResearchAgent
from app.config import get_settings
from app.llm import build_provider
from app.schemas import SearchCreate


async def main(queries: list[str]) -> None:
    db.init_db()
    s = get_settings()
    agent = ProductResearchAgent(s, build_provider(s))
    for q in queries:
        run = await agent.run(SearchCreate(query=q))
        print("=" * 100)
        print(f"Q: {q}\nstatus={run.status} target={run.target_currency} sources={run.sources_status}")
        if run.request:
            r = run.request
            print(f"request: lang={r.language} cat={r.category} kw={r.keywords} budget=({r.budget_min},{r.budget_max}) "
                  f"{r.currency} specs={[f'{x.name}{x.operator}{x.value}' for x in r.specs]} amb={r.ambiguities}")
        for st in run.trace:
            print(f"  #{st.step_no:02d} {st.kind:9s} {st.name:38s} {st.status:8s} {st.duration_ms:5d}ms"
                  f" {('ERR: ' + st.error) if st.error else ''}")
        for p in run.products[:6]:
            print(f"  [{p.rank}] {p.score:.3f} {p.product_key:22s} {p.name[:38]:38s} {p.price_converted} {p.target_currency}"
                  f" {p.availability} stale={p.is_stale} missing={p.missing_fields} conflicts={[c.field for c in p.conflicts]}")
        print(f"  excluded: {len(run.excluded)} e.g. {[(p.product_key, p.exclusion_reason) for p in run.excluded[:3]]}")
        if run.recommendation:
            print(f"  REC ({run.recommendation.generated_by}): {run.recommendation.summary}")
        print(f"  warnings: {run.warnings}")
        print(f"  llm: {run.recorder.totals}  duration={run.duration_ms}ms")


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1:] or ["gaming laptop under $1000 with 16GB RAM"]))
