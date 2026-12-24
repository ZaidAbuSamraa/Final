export type Lang = "ar" | "en";
export type ChecklistKey = "accuracy" | "relevance" | "brand_tone" | "format";
export type CampaignStatus = "queued" | "running" | "failed" | "in_review" | "approved";

export interface Colors { primary: string; accent: string; background: string; text: string }
export interface Brand {
  id: string; name: string; name_ar: string; description: string; voice: string; dos: string[]; donts: string[];
  banned_terms: string[]; required_hashtags: string[]; colors: Colors; is_synthetic: boolean;
}
export type BrandInput = Omit<Brand, "id" | "is_synthetic">;

export interface Brief {
  title: string; brand_id: string; product_name: string; product_name_ar: string; product_type: "product" | "service";
  description: string; facts: string[]; offer: string; audience: string; objectives: string[]; tone: string;
  language: "ar" | "en" | "both"; platforms: string[]; constraints: string[]; must_include: string[]; link: string | null;
}

export interface Issue {
  code: string; severity: "block" | "warn"; checklist: ChecklistKey; field: string; message: string; quote: string;
  source: "rule" | "ai";
}
export type Json = string | number | boolean | null | Json[] | { [key: string]: Json };
export type Body = { [key: string]: Json };

export interface Version {
  version: number; body: Body; source: "generated" | "revised" | "regenerated" | "edited" | "restored"; author: string;
  instruction: string | null; issues: Issue[]; scores: Record<ChecklistKey, number> | null; created_at: string;
  rendered: Partial<Record<Lang, string>>;
}
export interface Item {
  id: string; key: string; kind: "headlines" | "description" | "ctas" | "caption" | "plan_day"; language: Lang | "both";
  platform: string | null; status: "pending" | "approved" | "rejected"; review_note: string | null;
  human_checklist: Record<ChecklistKey, boolean> | null; reviewed_by: string | null; reviewed_at: string | null;
  current_version: number; versions: Version[];
}

export interface ImageAttributes {
  product_type: string; summary: string; colors: string[]; materials: string[]; shape: string; visible_text: string[];
  setting: string; uncertain: string[];
}
export interface Asset {
  id: string; campaign_id: string | null; kind: "reference" | "generated" | "creative"; status: "generating" | "ready" | "failed";
  approval: "pending" | "approved" | "rejected"; width: number | null; height: number | null; size_bytes: number | null;
  sha256: string | null; ai_generated: boolean; details: Record<string, Json>; attributes: ImageAttributes | null;
  error: string | null; reviewed_by: string | null; created_at: string;
}

export interface Usage {
  calls: number; failed: number; rate_limit_waits: number; input_tokens: number; output_tokens: number; latency_ms: number;
  estimated_cost_usd: number; cost_complete: boolean;
}
export interface CampaignSummary {
  id: string; title: string; status: CampaignStatus; stage: string; error: string | null;
  brand: { id: string; name: string; name_ar: string; colors: Colors }; product_name: string; language: string; platforms: string[];
  items: { total: number; approved: number; pending: number; rejected: number; blocked: number };
  cover_asset_id: string | null; created_at: string; updated_at: string; approved_by: string | null;
}
export interface Analysis {
  audience_insight: string; key_messages: string[]; angles: string[]; tone_guide_ar: string; tone_guide_en: string;
  risks: string[]; missing_info: string[]; visual_concepts: { title: string; prompt: string }[];
}
export interface PipelineEvent {
  id: number; stage: string; status: "started" | "completed" | "skipped" | "failed" | "warning"; message: string;
  details: Record<string, Json>; duration_ms: number | null; created_at: string;
}
export interface ModelCall {
  id: number; purpose: string; provider: string; model: string; prompt: string; ok: boolean; error: string | null;
  latency_ms: number; input_tokens: number; output_tokens: number; estimated_cost_usd: number | null; created_at: string;
}
export interface AuditEntry { id: number; actor: string; action: string; details: Record<string, Json>; created_at: string }
export interface CampaignDetail extends Omit<CampaignSummary, "brand"> {
  brand: Brand; brief: Brief; analysis: Analysis | null; approved_at: string | null; items_detail: Item[]; assets: Asset[];
  usage: Usage; events: PipelineEvent[]; model_calls: ModelCall[]; audit: AuditEntry[];
}

export interface PlatformSpec {
  key: string; label: string; max_chars: number; target_chars: number; hashtags: [number, number]; guidance: string;
  formats: string[]; creative_size: [number, number];
}
export interface Meta {
  models: { english: string; arabic: string; vision: string; provider: string; configured: boolean; image: { provider: string; model: string; configured: boolean } };
  prompts: Record<string, string>; platforms: PlatformSpec[]; checklist: Record<ChecklistKey, string>; stages: string[];
  tones: string[]; objectives: string[]; fault_injection: boolean; limits: { upload_mb: number; reference_images: number };
  publishing: string;
}
export interface Template {
  key: string; name: string; name_ar: string; description: string;
  defaults: Partial<Pick<Brief, "objectives" | "tone" | "platforms" | "constraints">>; ask_for: string[];
}
export interface Sample { key: string; name: string; sample_image: string; brief: Brief }
export interface Metrics {
  campaigns: Record<string, number>; items: { total: number; approved: number; pending: number; rejected: number };
  quality: { first_draft_clean_rate: number | null; current_clean_rate: number | null; average_scores: Record<string, number>; top_issues: [string, number][] };
  versions: Record<string, number>; assets: { kind: string; status: string; count: number }[]; usage: Usage;
  usage_by_purpose: (Usage & { purpose: string; model: string })[];
}
