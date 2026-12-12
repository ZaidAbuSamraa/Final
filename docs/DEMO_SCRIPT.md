# Demo Script (≈ 4 minutes)

Before recording: start the backend and frontend, configure an LLM in `.env`, and clear old history if you want a clean list.

| Time | Show | Say |
|---|---|---|
| 0:00–0:20 | Search page: tools, ranking weights, guard rails | "A buyer types a request in Arabic or English. The agent plans, calls tools, normalizes and ranks, then gives a source-backed recommendation. These are its tools, its explicit ranking criteria and its limits." |
| 0:20–1:20 | Run `gaming laptop under $1000 with 16GB RAM` | Point at: the structured JSON request; the recommendation card (AI-written, grounding checked, evidence badges); ≥ 3 ranked products with **source links** and retrieval time; the "why?" score breakdown; the **stale data** badge on the ThinkPad; the comparison tab |
| 1:20–1:50 | Agent trace tab | "Every step: intent, the LLM plan, both searches running concurrently, normalization with merged duplicates, ranking with exclusion reasons, comparison, recommendation. Each step has its input, output, duration and attempts." |
| 1:50–2:20 | Run `سماعات عزل ضوضاء تحت 300 شيكل` | Arabic request, budget in shekels, prices converted with live ECB rates (rate source shown), an Arabic recommendation, noise-cancelling spec checks (met / unknown) |
| 2:20–2:45 | Run `I need a phone under 500` and `something nice for my mom` | Ambiguous currency → assumption + warning. Unclear request → clarification question, **no tools run** |
| 2:45–3:10 | Run `laptop under $100 with 64GB RAM` | No match → nothing invented. The excluded tab shows exactly why each candidate was rejected |
| 3:10–3:35 | Tick "External product API unavailable", run any query | The external tool fails after 3 bounded attempts (trace), status "completed with warnings", catalog-only results, nothing fabricated |
| 3:35–3:50 | Run `Samsung Galaxy S10 phone` | Same phone in both sources → merged, **price + availability conflict** shown with its resolution (fresher source wins) |
| 3:50–4:10 | History (filters) → export CSV/JSON → AI usage page | Stored searches, filters, export, tokens/latency/cost per purpose |

Optional extra: the prompt-injection query on the search page. The trace shows the security flag, and the
recommendation stays limited to real products.
