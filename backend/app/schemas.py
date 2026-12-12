"""Domain schemas shared by the agent, the API and the persistence layer.

Every LLM output is validated against one of these models before it is used.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

# Live ECB rates (Frankfurter) + currencies with an official fixed USD peg.
SUPPORTED_CURRENCIES = ("USD", "EUR", "GBP", "ILS", "TRY", "JOD", "SAR", "AED", "QAR")
CATEGORIES = (
    "laptops",
    "smartphones",
    "tablets",
    "headphones",
    "monitors",
    "smartwatches",
    "cameras",
    "accessories",
    "other",
)
SpecOperator = Literal[">=", "<=", "=", "contains"]
Availability = Literal["in_stock", "low_stock", "out_of_stock", "unknown"]
SearchStatus = Literal[
    "completed", "completed_with_warnings", "no_match", "needs_clarification", "failed"
]


# --------------------------------------------------------------------------- #
# Search request (output of intent extraction)
# --------------------------------------------------------------------------- #
class SpecRequirement(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., min_length=1, max_length=40, description="canonical spec key, e.g. ram_gb")
    operator: SpecOperator = ">="
    value: str = Field(..., min_length=1, max_length=60)

    @field_validator("name")
    @classmethod
    def _norm_name(cls, v: str) -> str:
        return v.strip().lower().replace(" ", "_")


class SearchRequest(BaseModel):
    """Validated, structured representation of a natural-language product request."""

    model_config = ConfigDict(extra="forbid")

    raw_query: str = Field(..., min_length=2, max_length=500)
    language: Literal["ar", "en", "mixed"]
    category: str | None = None
    keywords: list[str] = Field(default_factory=list, max_length=8)
    brands: list[str] = Field(default_factory=list, max_length=6)
    budget_min: float | None = Field(None, ge=0)
    budget_max: float | None = Field(None, ge=0)
    currency: str | None = None
    budget_is_approximate: bool = False
    specs: list[SpecRequirement] = Field(default_factory=list, max_length=8)
    must_be_in_stock: bool = False
    ambiguities: list[str] = Field(default_factory=list, max_length=8)
    assumptions: list[str] = Field(default_factory=list, max_length=8)
    needs_clarification: bool = False
    clarification_question: str | None = Field(None, max_length=300)

    @field_validator("category")
    @classmethod
    def _valid_category(cls, v: str | None) -> str | None:
        if v is None:
            return None
        v = v.strip().lower()
        return v if v in CATEGORIES else "other"

    @field_validator("currency")
    @classmethod
    def _valid_currency(cls, v: str | None) -> str | None:
        if v is None:
            return None
        v = v.strip().upper()
        if v not in SUPPORTED_CURRENCIES:
            raise ValueError(f"unsupported currency {v!r}; supported: {', '.join(SUPPORTED_CURRENCIES)}")
        return v

    @field_validator("keywords", "brands")
    @classmethod
    def _clean_terms(cls, v: list[str]) -> list[str]:
        out: list[str] = []
        for term in v:
            term = " ".join(term.split())[:40]
            if term and term.lower() not in {t.lower() for t in out}:
                out.append(term)
        return out

    @model_validator(mode="after")
    def _budget_consistency(self) -> "SearchRequest":
        if self.budget_min is not None and self.budget_max is not None and self.budget_min > self.budget_max:
            # Swap rather than reject: "between 900 and 600" is a user slip, not an attack.
            self.budget_min, self.budget_max = self.budget_max, self.budget_min
            self.assumptions.append("budget_min was larger than budget_max; values were swapped")
        if self.needs_clarification and not self.clarification_question:
            raise ValueError("clarification_question is required when needs_clarification is true")
        return self


# --------------------------------------------------------------------------- #
# Normalized product records
# --------------------------------------------------------------------------- #
class SourceRef(BaseModel):
    source: str
    source_id: str
    url: str
    retrieved_at: datetime
    price: float | None = None
    currency: str | None = None


class FieldConflict(BaseModel):
    field: str
    values: list[dict[str, Any]]  # [{"source": ..., "value": ...}]
    resolution: str


class ProductRecord(BaseModel):
    product_key: str
    name: str
    brand: str | None = None
    category: str | None = None
    price: float | None = None  # in original currency of the primary source
    currency: str | None = None
    price_converted: float | None = None  # in the request's target currency
    target_currency: str | None = None
    fx_rate: float | None = None
    fx_source: str | None = None
    availability: Availability = "unknown"
    stock: int | None = None
    rating: float | None = None
    specs: dict[str, Any] = Field(default_factory=dict)
    source: str
    source_id: str
    source_url: str
    retrieved_at: datetime
    data_updated_at: datetime | None = None
    is_stale: bool = False
    missing_fields: list[str] = Field(default_factory=list)
    conflicts: list[FieldConflict] = Field(default_factory=list)
    sources: list[SourceRef] = Field(default_factory=list)
    # filled by ranking
    score: float | None = None
    score_breakdown: dict[str, float] = Field(default_factory=dict)
    spec_checks: list[dict[str, Any]] = Field(default_factory=list)
    rank: int | None = None
    included: bool = True
    exclusion_reason: str | None = None


# --------------------------------------------------------------------------- #
# Recommendation
# --------------------------------------------------------------------------- #
class RecommendationReason(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(..., min_length=3, max_length=400)
    evidence_product_keys: list[str] = Field(default_factory=list, max_length=5)


class Recommendation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    recommended_product_key: str | None
    alternative_product_keys: list[str] = Field(default_factory=list, max_length=3)
    summary: str = Field(..., min_length=3, max_length=800)
    reasons: list[RecommendationReason] = Field(default_factory=list, max_length=6)
    caveats: list[str] = Field(default_factory=list, max_length=6)
    generated_by: Literal["llm", "template"] = "llm"
    grounding_passed: bool = True
    grounding_issues: list[str] = Field(default_factory=list)


# --------------------------------------------------------------------------- #
# Agent trace
# --------------------------------------------------------------------------- #
class AgentStep(BaseModel):
    step_no: int
    kind: Literal["intent", "plan", "tool", "replan", "guard", "normalize", "rank", "recommend", "security"]
    name: str
    status: Literal["ok", "error", "skipped", "blocked", "warning"]
    input: dict[str, Any] = Field(default_factory=dict)
    output: dict[str, Any] = Field(default_factory=dict)
    error: str | None = None
    attempts: int = 1
    duration_ms: int = 0
    started_at: datetime


# --------------------------------------------------------------------------- #
# API payloads
# --------------------------------------------------------------------------- #
class SearchCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str = Field(..., min_length=2, max_length=500)
    target_currency: str | None = None
    simulate_failures: list[Literal["external_api", "fx_api", "catalog", "llm"]] = Field(default_factory=list)
    include_external: bool = True

    @field_validator("query")
    @classmethod
    def _strip(cls, v: str) -> str:
        v = "".join(ch for ch in v if ch.isprintable() or ch in "\n\t").strip()
        if len(v) < 2:
            raise ValueError("query is empty after removing control characters")
        return v

    @field_validator("target_currency")
    @classmethod
    def _cur(cls, v: str | None) -> str | None:
        if v is None or v == "":
            return None
        v = v.upper()
        if v not in SUPPORTED_CURRENCIES:
            raise ValueError(f"unsupported currency {v!r}")
        return v


class LLMUsage(BaseModel):
    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    estimated_cost_usd: float | None = 0.0
    latency_ms: int = 0


class SearchResult(BaseModel):
    id: str
    created_at: datetime
    query: str
    status: SearchStatus
    request: SearchRequest | None
    target_currency: str | None
    products: list[ProductRecord]
    excluded_products: list[ProductRecord]
    recommendation: Recommendation | None
    comparison: dict[str, Any] | None
    warnings: list[str]
    trace: list[AgentStep]
    sources_status: dict[str, str]
    llm: dict[str, Any]
    usage: LLMUsage
    duration_ms: int
