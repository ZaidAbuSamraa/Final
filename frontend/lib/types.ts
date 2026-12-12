// Mirrors backend/app/schemas.py

export type Availability = "in_stock" | "low_stock" | "out_of_stock" | "unknown";
export type SearchStatus = "completed" | "completed_with_warnings" | "no_match" | "needs_clarification" | "failed";

export interface SpecRequirement {
  name: string;
  operator: ">=" | "<=" | "=" | "contains";
  value: string;
}

export interface SearchRequest {
  raw_query: string;
  language: "ar" | "en" | "mixed";
  category: string | null;
  keywords: string[];
  brands: string[];
  budget_min: number | null;
  budget_max: number | null;
  currency: string | null;
  budget_is_approximate: boolean;
  specs: SpecRequirement[];
  must_be_in_stock: boolean;
  ambiguities: string[];
  assumptions: string[];
  needs_clarification: boolean;
  clarification_question: string | null;
}

export interface SourceRef {
  source: string;
  source_id: string;
  url: string;
  retrieved_at: string;
  price: number | null;
  currency: string | null;
}

export interface FieldConflict {
  field: string;
  values: Record<string, unknown>[];
  resolution: string;
}

export interface SpecCheck {
  spec: string;
  operator: string;
  required: string;
  actual: unknown;
  status: "met" | "unmet" | "unknown";
}

export interface ProductRecord {
  product_key: string;
  name: string;
  brand: string | null;
  category: string | null;
  price: number | null;
  currency: string | null;
  price_converted: number | null;
  target_currency: string | null;
  fx_rate: number | null;
  fx_source: string | null;
  availability: Availability;
  stock: number | null;
  rating: number | null;
  specs: Record<string, string | number>;
  source: string;
  source_id: string;
  source_url: string;
  retrieved_at: string;
  data_updated_at: string | null;
  is_stale: boolean;
  missing_fields: string[];
  conflicts: FieldConflict[];
  sources: SourceRef[];
  score: number | null;
  score_breakdown: Record<string, number>;
  spec_checks: SpecCheck[];
  rank: number | null;
  included: boolean;
  exclusion_reason: string | null;
}

export interface Recommendation {
  recommended_product_key: string | null;
  alternative_product_keys: string[];
  summary: string;
  reasons: { text: string; evidence_product_keys: string[] }[];
  caveats: string[];
  generated_by: "llm" | "template";
  grounding_passed: boolean;
  grounding_issues: string[];
}

export interface AgentStep {
  step_no: number;
  kind: string;
  name: string;
  status: "ok" | "error" | "skipped" | "blocked" | "warning";
  input: Record<string, unknown>;
  output: Record<string, unknown>;
  error: string | null;
  attempts: number;
  duration_ms: number;
  started_at: string;
}

export interface LLMCall {
  purpose: string;
  model: string;
  prompt: string;
  ok: boolean;
  error: string | null;
  latency_ms: number;
  input_tokens: number;
  output_tokens: number;
  estimated_cost_usd: number | null;
}

export interface SearchResult {
  id: string;
  created_at: string;
  query: string;
  status: SearchStatus;
  request: SearchRequest | null;
  target_currency: string | null;
  products: ProductRecord[];
  excluded_products: ProductRecord[];
  recommendation: Recommendation | null;
  comparison: {
    spec_keys: string[];
    rows: unknown[];
    highlights: Record<string, string>;
  } | null;
  warnings: string[];
  trace: AgentStep[];
  sources_status: Record<string, string>;
  llm: { provider: string | null; model: string | null; configured: boolean; calls: LLMCall[] };
  usage: { calls: number; input_tokens: number; output_tokens: number; estimated_cost_usd: number | null; latency_ms: number };
  duration_ms: number;
}

export interface HistoryItem {
  id: string;
  created_at: string;
  query: string;
  status: SearchStatus;
  language: string | null;
  category: string | null;
  result_count: number;
  top_product: string | null;
  duration_ms: number;
  warnings: number;
}

export interface Meta {
  tools: { name: string; description: string; source: string }[];
  ranking: { weights: Record<string, number>; criteria: Record<string, string> };
  limits: Record<string, number>;
  prompts: { name: string; version: string; hash: string }[];
  currencies: string[];
  categories: string[];
  fault_injection_enabled: boolean;
  stale_after_days: number;
}
