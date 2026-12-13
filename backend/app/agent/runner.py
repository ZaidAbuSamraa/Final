"""The product-research agent loop.

intent -> plan (LLM) -> guarded tool execution -> optional re-plan -> normalize & de-duplicate
-> rank -> compare -> evidence-backed recommendation.

Safety rails: tool allowlist + argument validation (ToolRegistry), per-tool timeout and bounded
retries, a hard cap on tool steps (AGENT_MAX_STEPS), a cap on re-plans, duplicate-call blocking,
and deterministic fallbacks whenever the LLM is unavailable.
"""
from __future__ import annotations

import asyncio
import json
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

import httpx
from pydantic import BaseModel, ConfigDict, Field

from ..config import Settings
from ..llm import CallRecorder, LLMError, LLMProvider, call_structured
from ..prompts import PLAN_PROMPT
from ..schemas import AgentStep, ProductRecord, Recommendation, SearchCreate, SearchRequest
from . import rules
from .intent import extract_intent
from .normalize import deduplicate, normalize_raw
from .ranking import rank_products
from .recommend import recommend
from .tools import build_registry
from .tools.base import ToolContext, ToolOutcome, ToolRegistry
from .tools.compare import build_comparison
from .tools.fx import FxService

SEARCH_TOOLS = {"search_catalog", "search_external_products"}
SOURCE_LABELS = {"catalog": "catalog", "external_api": "external_api", "fx_api": "fx_api"}


class PlannedStep(BaseModel):
    model_config = ConfigDict(extra="ignore")

    tool: str
    purpose: str = ""
    arguments: dict[str, Any] = Field(default_factory=dict)


class PlanOutput(BaseModel):
    model_config = ConfigDict(extra="ignore")

    rationale: str = ""
    steps: list[PlannedStep] = Field(default_factory=list)
    done: bool = False


@dataclass
class AgentRun:
    query: str
    status: str = "completed"
    request: SearchRequest | None = None
    target_currency: str | None = None
    products: list[ProductRecord] = field(default_factory=list)
    excluded: list[ProductRecord] = field(default_factory=list)
    recommendation: Recommendation | None = None
    comparison: dict[str, Any] | None = None
    warnings: list[str] = field(default_factory=list)
    trace: list[AgentStep] = field(default_factory=list)
    tool_payloads: list[dict[str, Any]] = field(default_factory=list)
    sources_status: dict[str, str] = field(default_factory=dict)
    recorder: CallRecorder = field(default_factory=CallRecorder)
    llm_info: dict[str, Any] = field(default_factory=dict)
    duration_ms: int = 0

    def step(self, kind: str, name: str, status: str, *, input: dict | None = None, output: dict | None = None,
             error: str | None = None, attempts: int = 1, started: float | None = None) -> AgentStep:
        s = AgentStep(
            step_no=len(self.trace) + 1, kind=kind, name=name, status=status, input=input or {},  # type: ignore[arg-type]
            output=output or {}, error=error, attempts=attempts,
            duration_ms=int((time.perf_counter() - started) * 1000) if started else 0,
            started_at=datetime.now(timezone.utc),
        )
        self.trace.append(s)
        return s


def _call_signature(tool: str, args: dict[str, Any]) -> str:
    clean = {k: (v.lower() if isinstance(v, str) else v) for k, v in sorted(args.items()) if v is not None}
    return tool + json.dumps(clean, sort_keys=True, default=str)


def deterministic_plan(req: SearchRequest, target_currency: str, include_external: bool) -> PlanOutput:
    """Used when the LLM planner is unavailable: the same plan a careful human would make."""
    query = req.keywords[0] if req.keywords else (req.category or req.raw_query[:40])
    steps = [PlannedStep(tool="search_catalog", purpose="search the internal catalog", arguments={
        "query": query, "category": req.category, "max_price": req.budget_max,
        "currency": req.currency or target_currency, "brand": req.brands[0] if len(req.brands) == 1 else None,
        "limit": 15,
    })]
    if include_external:
        steps.append(PlannedStep(tool="search_external_products", purpose="search the live external API",
                                 arguments={"query": query, "category": req.category, "limit": 15}))
    if req.budget_max is not None and (req.currency or target_currency) != "USD":
        steps.append(PlannedStep(tool="convert_currency", purpose="express the budget in USD (external prices)",
                                 arguments={"amount": req.budget_max, "from_currency": req.currency or target_currency,
                                            "to_currency": "USD"}))
    return PlanOutput(rationale="deterministic fallback plan (LLM planner unavailable)", steps=steps)


class ProductResearchAgent:
    def __init__(self, settings: Settings, provider: LLMProvider | None, registry: ToolRegistry | None = None,
                 http: httpx.AsyncClient | None = None):
        self.settings = settings
        self.provider = provider if (provider is not None and provider.configured) else None
        self.registry = registry or build_registry()
        self._http = http

    # ------------------------------------------------------------------ #
    async def run(self, payload: SearchCreate) -> AgentRun:
        started_all = time.perf_counter()
        run = AgentRun(query=payload.query)
        simulate = set(payload.simulate_failures) if self.settings.fault_injection_enabled else set()
        if payload.simulate_failures and not simulate:
            run.warnings.append("fault injection is disabled in this environment; simulate_failures ignored")
        llm_fail = "llm" in simulate
        run.llm_info = {
            "provider": self.provider.provider_name if self.provider else None,
            "model": self.provider.model if self.provider else None,
            "configured": self.provider is not None,
        }
        run.sources_status = {"llm": "ok" if self.provider else "not_configured", "catalog": "not_called",
                              "external_api": "not_called" if payload.include_external else "disabled",
                              "fx_api": "not_called"}

        own_http = self._http is None
        http = self._http or httpx.AsyncClient(timeout=self.settings.tool_timeout_s,
                                               headers={"User-Agent": "grids-product-research-agent/1.0"})
        try:
            await self._run(run, payload, http, simulate, llm_fail)
        except Exception as exc:  # last-resort guard: never leak a stack trace to the client
            run.status = "failed"
            run.warnings.append(f"internal error: {type(exc).__name__}")
            run.step("guard", "unexpected_error", "error", error=f"{type(exc).__name__}: {exc}"[:300])
        finally:
            if own_http:
                await http.aclose()
        run.duration_ms = int((time.perf_counter() - started_all) * 1000)
        return run

    # ------------------------------------------------------------------ #
    async def _run(self, run: AgentRun, payload: SearchCreate, http: httpx.AsyncClient, simulate: set[str],
                   llm_fail: bool) -> None:
        s = self.settings

        # 1) Security screening (flag only; the query is always handled as data).
        flags = rules.detect_injection(payload.query)
        if flags:
            run.warnings.append("possible prompt-injection text detected in the query; it was treated as data only")
            run.step("security", "prompt_injection_screen", "warning", output={"matches": flags})

        # 2) Intent extraction -> validated SearchRequest.
        t0 = time.perf_counter()
        req, err = await extract_intent(self.provider, payload.query, run.recorder, llm_fail=llm_fail)
        if err:
            run.sources_status["llm"] = "error" if self.provider else "not_configured"
            run.warnings.append(f"LLM unavailable for intent extraction; used the rule-based parser ({err})")
        target = payload.target_currency or req.currency or s.default_currency
        if req.currency is None and (req.budget_max is not None or req.budget_min is not None):
            req.assumptions.append(f"budget currency not stated; assumed {target}")
            req.currency = target
        run.request, run.target_currency = req, target
        run.step("intent", "extract_search_request", "warning" if err else "ok",
                 input={"query": payload.query}, output=req.model_dump(exclude={"raw_query"}),
                 error=err, started=t0)
        if req.ambiguities:
            run.warnings.extend(f"ambiguity: {a}" for a in req.ambiguities)

        if req.needs_clarification:
            run.status = "needs_clarification"
            run.step("guard", "clarification_required", "skipped",
                     output={"question": req.clarification_question}, error="no searchable product in the request")
            return

        fx = FxService(http, s.fx_api_base_url, fail="fx_api" in simulate)
        ctx = ToolContext(settings=s, http=http, fx=fx, target_currency=target, simulate_failures=simulate)
        executed: set[str] = set()
        observations: list[dict[str, Any]] = []
        tool_steps = 0
        norm_warnings: list[str] = []

        async def execute(steps: list[PlannedStep], origin: str) -> None:
            nonlocal tool_steps
            runnable: list[PlannedStep] = []
            for st in steps:
                sig = _call_signature(st.tool, st.arguments)
                if sig in executed:
                    run.step("guard", f"skip_duplicate:{st.tool}", "skipped", input=st.arguments,
                             error="identical call already executed")
                    continue
                if tool_steps >= s.agent_max_steps:
                    run.step("guard", "step_limit_reached", "warning", input={"tool": st.tool},
                             error=f"AGENT_MAX_STEPS={s.agent_max_steps} reached; remaining steps dropped")
                    run.warnings.append("agent step limit reached")
                    break
                executed.add(sig)
                tool_steps += 1
                runnable.append(st)
            # independent tool calls run concurrently (compare_products is never planned; see _plan)
            outcomes = await asyncio.gather(*(self.registry.execute(st.tool, st.arguments, ctx) for st in runnable))
            for st, outcome in zip(runnable, outcomes):
                await self._record_outcome(run, ctx, st, outcome, origin, observations, norm_warnings)

        # 3) Plan.
        plan, plan_err = await self._plan(run, req, target, payload, observations, "initial",
                                          s.agent_max_steps, llm_fail)
        planned_tools = {st.tool for st in plan.steps}
        # Guard: the plan must consult both data sources (policy, not left to the model).
        for tool, args in (
            ("search_catalog", {"query": (req.keywords or [req.category or "product"])[0], "category": req.category,
                                "max_price": req.budget_max, "currency": req.currency or target, "limit": 15}),
            ("search_external_products", {"query": (req.keywords or [req.category or "product"])[0],
                                          "category": req.category, "limit": 15}),
        ):
            if tool == "search_external_products" and not payload.include_external:
                plan.steps = [st for st in plan.steps if st.tool != tool]
                continue
            if tool not in planned_tools:
                plan.steps.append(PlannedStep(tool=tool, purpose="added by policy guard", arguments=args))
                run.step("guard", f"add_missing_step:{tool}", "warning", input=args,
                         error="planner did not include a required data source")
        await execute(plan.steps, "plan")

        # 4) Re-plan when searches failed or found nothing relevant (bounded).
        for replan_no in range(1, s.agent_max_replans + 1):
            relevant = [p for p in ctx.products.values() if not req.category or p.category == req.category]
            failed = [o for o in observations if o["status"] != "ok" and o["tool"] in SEARCH_TOOLS]
            if relevant and not failed:
                break
            remaining = s.agent_max_steps - tool_steps
            if remaining <= 0:
                break
            if self.provider and not llm_fail:
                plan, _ = await self._plan(run, req, target, payload, observations, f"replan {replan_no}",
                                           remaining, llm_fail, kind="replan")
                if plan.done or not plan.steps:
                    break
                await execute(plan.steps[:remaining], f"replan {replan_no}")
            else:
                # Deterministic broadening: retry with just the category keyword, once.
                broad = rules.CATEGORY_KEYWORD_EN.get(req.category or "", None)
                if replan_no > 1 or not broad:
                    break
                steps = [PlannedStep(tool="search_catalog", purpose="broadened search",
                                     arguments={"query": broad, "category": req.category, "limit": 20})]
                if payload.include_external:
                    steps.append(PlannedStep(tool="search_external_products", purpose="broadened search",
                                             arguments={"query": broad, "category": req.category, "limit": 20}))
                run.step("replan", "deterministic_broaden", "ok", output={"steps": [st.model_dump() for st in steps]})
                await execute(steps, "replan (deterministic)")

        # 5) Normalize + de-duplicate.
        t0 = time.perf_counter()
        merged, merges = deduplicate(list(ctx.products.values()))
        run.warnings.extend(sorted(set(norm_warnings)))
        run.step("normalize", "normalize_and_deduplicate", "ok", started=t0, output={
            "records_in": len(ctx.products), "records_out": len(merged), "merged_duplicates": merges,
            "missing_price": [p.product_key for p in merged if p.price is None],
            "stale": [p.product_key for p in merged if p.is_stale],
            "conflicts": [p.product_key for p in merged if p.conflicts],
        })

        # 6) Rank with explicit criteria.
        t0 = time.perf_counter()
        included, excluded = rank_products(merged, req, s.ranking_weights)
        run.products, run.excluded = included, excluded
        run.step("rank", "rank_by_explicit_criteria", "ok", started=t0, output={
            "weights": s.ranking_weights, "included": len(included), "excluded": len(excluded),
            "top": [{"rank": p.rank, "key": p.product_key, "score": p.score} for p in included[:5]],
            "exclusions": [{"key": p.product_key, "reason": p.exclusion_reason} for p in excluded[:15]],
        })

        # 7) Final comparison of the top-ranked products (through the registry, so it is traced/validated).
        if included:
            ctx.products = {p.product_key: p for p in included}
            keys = [p.product_key for p in included[:5]]
            outcome = await self.registry.execute("compare_products", {"product_keys": keys}, ctx)
            run.comparison = outcome.data if outcome.ok else build_comparison(included[:5])
            run.step("tool", "compare_products", outcome.status, input={"product_keys": keys},
                     output={"spec_keys": run.comparison.get("spec_keys"), "highlights": run.comparison.get("highlights")},
                     error=outcome.error, attempts=outcome.attempts)

        # 8) Recommendation.
        t0 = time.perf_counter()
        rec, rec_err = await recommend(self.provider, included, excluded, req, s.ranking_weights, run.recorder,
                                       llm_fail=llm_fail)
        run.recommendation = rec
        if rec_err:
            run.warnings.append(rec_err)
        run.step("recommend", "evidence_backed_recommendation", "warning" if rec_err else "ok", started=t0,
                 output={"generated_by": rec.generated_by, "recommended": rec.recommended_product_key,
                         "grounding_issues": rec.grounding_issues}, error=rec_err)

        # 9) Final status.
        if not included:
            run.status = "no_match"
        elif run.warnings or any(v == "error" for v in run.sources_status.values()):
            run.status = "completed_with_warnings"
        else:
            run.status = "completed"

    # ------------------------------------------------------------------ #
    async def _plan(self, run: AgentRun, req: SearchRequest, target: str, payload: SearchCreate,
                    observations: list[dict[str, Any]], mode: str, remaining: int, llm_fail: bool,
                    kind: str = "plan") -> tuple[PlanOutput, str | None]:
        t0 = time.perf_counter()
        err: str | None = None
        if self.provider is not None:
            try:
                plan = await call_structured(
                    self.provider, PLAN_PROMPT,
                    {"query": req.raw_query, "request_json": req.model_dump_json(exclude={"raw_query"}),
                     "observations": json.dumps(observations, ensure_ascii=False, default=str)[:6000],
                     "remaining_steps": remaining, "mode": mode, "max_steps": self.settings.agent_max_steps},
                    PlanOutput, purpose=kind, recorder=run.recorder, max_tokens=1500, fail=llm_fail,
                )
                run.step(kind, f"llm_{kind}", "ok", started=t0, input={"mode": mode, "remaining_steps": remaining},
                         output=plan.model_dump())
                # Guard: comparison runs after ranking (step 9) on the ranked pool; a planned compare
                # would run before or alongside the searches and see no products.
                premature = [st for st in plan.steps if st.tool == "compare_products"]
                if premature:
                    plan.steps = [st for st in plan.steps if st.tool != "compare_products"]
                    run.step("guard", "drop_planned_step:compare_products", "skipped",
                             input={"planned": len(premature)},
                             error="compare_products runs automatically after ranking")
                plan.steps = plan.steps[:remaining]
                return plan, None
            except LLMError as exc:
                err = str(exc)
                run.sources_status["llm"] = "error"
                run.warnings.append(f"LLM planner unavailable; used the deterministic plan ({err})")
        plan = deterministic_plan(req, target, payload.include_external) if kind == "plan" else PlanOutput(done=True)
        run.step(kind, f"deterministic_{kind}", "warning" if err else "ok", started=t0, output=plan.model_dump(),
                 error=err)
        return plan, err

    async def _record_outcome(self, run: AgentRun, ctx: ToolContext, st: PlannedStep, outcome: ToolOutcome,
                              origin: str, observations: list[dict[str, Any]], norm_warnings: list[str]) -> None:
        source = self.registry.source_of(st.tool)
        if source:
            prev = run.sources_status.get(source)
            if outcome.ok:
                run.sources_status[source] = "ok"
            elif prev != "ok":
                run.sources_status[source] = "error" if outcome.status == "error" else prev or "not_called"
        if not outcome.ok and outcome.status == "error" and st.tool in SEARCH_TOOLS | {"convert_currency"}:
            run.warnings.append(f"{st.tool} failed: {outcome.error}")
        added = 0
        for raw in outcome.raw_items:
            rec, warns = await normalize_raw(raw, ctx.fx, ctx.target_currency, self.settings.stale_after_days)
            norm_warnings.extend(warns)
            if warns:
                run.sources_status["fx_api"] = "error"
            elif rec.fx_source and "Frankfurter" in rec.fx_source:
                run.sources_status["fx_api"] = "ok"
            if rec.product_key not in ctx.products:
                ctx.products[rec.product_key] = rec
                added += 1
        if st.tool == "convert_currency" and outcome.ok:
            run.sources_status["fx_api"] = "ok"
        summary = {k: v for k, v in outcome.data.items() if k != "items"}
        summary["items"] = outcome.data.get("items", [])[:10]
        summary["new_products"] = added
        run.step("tool", st.tool, outcome.status, input={**outcome.arguments, "_purpose": st.purpose, "_origin": origin},
                 output=summary, error=outcome.error, attempts=outcome.attempts)
        run.trace[-1].duration_ms = outcome.duration_ms
        run.tool_payloads.append({"step_no": run.trace[-1].step_no, "tool": st.tool, "ok": outcome.ok,
                                  "item_count": len(outcome.raw_items), "payload": {
                                      "arguments": outcome.arguments, "error": outcome.error,
                                      "items": outcome.raw_items[:20]}})
        observations.append({"tool": st.tool, "arguments": outcome.arguments, "status": outcome.status,
                             "error": outcome.error, "count": len(outcome.raw_items),
                             "sample": [{"name": r.get("name"), "price": r.get("price"), "currency": r.get("currency")}
                                        for r in outcome.raw_items[:5]],
                             "result": {k: v for k, v in outcome.data.items() if k in ("converted", "rate", "rate_source")}})
