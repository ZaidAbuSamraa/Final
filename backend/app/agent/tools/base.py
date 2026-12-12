"""Tool registry: argument validation, an allowlist, timeouts and bounded retries.

The agent (LLM) can only *propose* tool calls. Every call goes through `ToolRegistry.execute`,
which rejects unknown tools and invalid arguments before anything runs.
"""
from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

import httpx
from pydantic import BaseModel, ValidationError

from ...config import Settings
from ...schemas import ProductRecord


class ToolError(Exception):
    def __init__(self, message: str, *, retryable: bool = False):
        super().__init__(message)
        self.retryable = retryable


@dataclass
class ToolContext:
    settings: Settings
    http: httpx.AsyncClient
    fx: Any  # FxService (avoid import cycle)
    target_currency: str
    simulate_failures: set[str] = field(default_factory=set)
    products: dict[str, ProductRecord] = field(default_factory=dict)  # normalized pool, keyed by product_key


@dataclass
class ToolOutcome:
    tool: str
    ok: bool
    status: str  # ok | error | blocked
    arguments: dict[str, Any]
    data: dict[str, Any] = field(default_factory=dict)
    raw_items: list[dict[str, Any]] = field(default_factory=list)
    error: str | None = None
    attempts: int = 0
    duration_ms: int = 0


ToolFn = Callable[[ToolContext, Any], Awaitable[dict[str, Any]]]


@dataclass
class Tool:
    name: str
    description: str
    args_model: type[BaseModel]
    fn: ToolFn
    source: str  # key used for fault injection and the "sources status" panel


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, Tool] = {}

    def register(self, tool: Tool) -> None:
        self._tools[tool.name] = tool

    def names(self) -> list[str]:
        return list(self._tools)

    def describe(self) -> list[dict[str, Any]]:
        return [
            {"name": t.name, "description": t.description, "source": t.source,
             "arguments": t.args_model.model_json_schema()}
            for t in self._tools.values()
        ]

    def source_of(self, name: str) -> str | None:
        tool = self._tools.get(name)
        return tool.source if tool else None

    async def execute(self, name: str, raw_args: dict[str, Any], ctx: ToolContext) -> ToolOutcome:
        started = time.perf_counter()
        tool = self._tools.get(name)
        if tool is None:
            return ToolOutcome(name, False, "blocked", raw_args, error=f"tool {name!r} is not allowed")
        # Drop nulls the planner emits for arguments that do not apply to this tool.
        cleaned = {k: v for k, v in (raw_args or {}).items() if v is not None and k in tool.args_model.model_fields}
        try:
            args = tool.args_model.model_validate(cleaned)
        except ValidationError as exc:
            msg = "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors()[:4])
            return ToolOutcome(name, False, "blocked", cleaned, error=f"invalid arguments: {msg}")

        s = ctx.settings
        attempts = 0
        last_error = "unknown error"
        for attempt in range(1, s.tool_max_retries + 2):  # 1 try + N retries
            attempts = attempt
            try:
                if tool.source in ctx.simulate_failures:
                    raise ToolError(f"{tool.source} unavailable (simulated failure)", retryable=True)
                data = await asyncio.wait_for(tool.fn(ctx, args), timeout=s.tool_timeout_s)
                return ToolOutcome(
                    name, True, "ok", args.model_dump(), data=data, raw_items=data.pop("_raw_items", []),
                    attempts=attempts, duration_ms=int((time.perf_counter() - started) * 1000),
                )
            except asyncio.TimeoutError:
                last_error, retryable = f"timed out after {s.tool_timeout_s:.0f}s", True
            except ToolError as exc:
                last_error, retryable = str(exc), exc.retryable
            except httpx.HTTPError as exc:
                last_error, retryable = f"network error: {type(exc).__name__}", True
            if not retryable or attempt > s.tool_max_retries:
                break
            await asyncio.sleep(s.tool_retry_backoff_s * (2 ** (attempt - 1)))
        return ToolOutcome(
            name, False, "error", args.model_dump(), error=last_error, attempts=attempts,
            duration_ms=int((time.perf_counter() - started) * 1000),
        )
