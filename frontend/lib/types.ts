export type Channel = "web_form" | "email" | "whatsapp" | "telegram";
export type Priority = "low" | "medium" | "high";
export type RunState =
  | "received" | "classified" | "knowledge_retrieved" | "crm_updated" | "awaiting_approval" | "escalated"
  | "approved" | "sent" | "failed";

export interface TeamMember { id: string; name: string; role: string }
export interface CustomerView { id: string; name: string; company: string | null; email: string; phone: string; telegram: string; synthetic: boolean }

export interface Classification {
  language: string; category: string; intent: string; sentiment: string; urgency: Priority; confidence: number;
  is_sensitive: boolean; sensitive_reasons: string[]; injection_suspected: boolean;
  entities: { products?: string[]; order_id?: string | null; quantity?: number | null; company?: string | null; budget?: string | null };
  search_queries: string[]; summary: string; generated_by: "llm" | "rules"; llm_error: string | null;
}

export interface Sla { due_at: string | null; breached: boolean; responded_at: string | null; minutes_left: number | null }

export interface Draft {
  id: string; version: number; body: string; language: string; citations: string[]; generated_by: "llm" | "template" | "human";
  kind: "answer" | "holding"; grounding_issues: string[]; status: "pending" | "approved" | "rejected" | "superseded";
  created_by: string; created_at: string; reviewed_by: string | null; reviewed_at: string | null; review_note: string | null;
}

export interface RunSummary {
  id: string; state: RunState; route: "auto_draft" | "escalated" | null; reasons: string[]; priority: Priority | null;
  failed_step: string | null; error: string | null; attempts: Record<string, number>; created_at: string;
  decided_at: string | null; reviewed_at: string | null; sent_at: string | null; simulate_failure: string | null;
}

export interface WorkflowEvent {
  id: number; step: string; status: string; from_state: string | null; to_state: string | null; attempt: number;
  duration_ms: number; detail: Record<string, unknown> | null; created_at: string;
}

export interface RetrievedArticle {
  id: string; kind: string; title_en: string; title_ar: string; score: number; coverage: number; body_en: string | null; body_ar: string | null;
}

export interface Outbound {
  id: string; channel: string; recipient: string; status: string; sandbox: boolean; attempts: number; error: string | null;
  approved_by: string; provider_message_id: string | null; sent_at: string | null;
}

export interface LlmCall {
  purpose: string; model: string; prompt: string; ok: boolean; error: string | null; latency_ms: number;
  input_tokens: number; output_tokens: number; estimated_cost_usd: number | null;
}

export interface RunDetail extends RunSummary {
  message_id: string; classification: Classification | null; retrieved: RetrievedArticle[]; drafts: Draft[];
  events: WorkflowEvent[]; outbound: Outbound[]; llm_calls: LlmCall[];
}

export interface Reminder {
  id: string; lead_id: string; due_at: string; status: "pending" | "due" | "done" | "cancelled"; note: string; overdue: boolean;
  notified_at: string | null; completed_at: string | null; completed_by: string | null;
}

export interface Lead {
  id: string; status: string; interest: string | null; quantity: number | null; score: number; assigned_to: TeamMember | null;
  customer: CustomerView; conversation_id: string | null; created_at: string; updated_at: string; reminders: Reminder[];
}

export interface ConversationSummary {
  id: string; channel: Channel; subject: string | null; status: "open" | "closed"; priority: Priority | null; category: string | null;
  assigned_to: TeamMember | null; customer: CustomerView; message_count: number;
  last_message: { direction: string; body: string; at: string } | null; latest_run: RunSummary | null;
  classification: Classification | null; sla: Sla; created_at: string; last_message_at: string;
}

export interface Message { id: string; direction: "inbound" | "outbound"; channel: string; subject: string | null; body: string; sandbox: boolean; created_at: string }
export interface AuditEntry { actor: string; action: string; entity_type: string; entity_id: string; details: Record<string, unknown> | null; created_at: string }

export interface ConversationDetail extends ConversationSummary {
  messages: Message[]; runs: RunDetail[]; lead: Lead | null; audit: AuditEntry[];
}

export interface ApprovalItem {
  run: RunSummary; conversation_id: string; channel: Channel; customer: CustomerView; assigned_to: TeamMember | null;
  message: { body: string; created_at: string }; classification: Classification | null; draft: Draft | null; sla: Sla;
}

export interface WorkflowRow extends RunSummary {
  conversation_id: string; channel: Channel; message_preview: string; category: string | null; classified_by: string | null;
  retries: number; last_event: { step: string; status: string; at: string } | null;
}

export interface WebhookDelivery {
  id: string; channel: string; idempotency_key: string; source: string; signature_checked: boolean; message_id: string;
  duplicate_count: number; last_duplicate_at: string | null; received_at: string;
}

export interface SampleMessage {
  id: string; channel: Channel; sender: Record<string, string>; subject?: string; text: string;
  label: { category: string; intent: string; route: string; urgency: string; sentiment: string; sensitive: boolean };
}

export interface KbArticle { id: string; kind: string; title_en: string; title_ar: string; body_en: string; body_ar: string; tags: string[] }

export interface Meta {
  business: string; channels: Channel[]; categories: string[]; intents: string[]; lead_statuses: string[];
  failure_points: string[]; team: TeamMember[]; policy: { rule: string; when: string; effect: string }[];
  prompts: Record<string, string>; llm: { provider: string; model: string; configured: boolean };
  thresholds: Record<string, unknown>; outbound_mode: "sandbox" | "live";
  integrations: { telegram: { configured: boolean; polling: boolean; live_send: boolean }; email: string; whatsapp: string };
  webhook_signing: boolean;
}

export interface Counters { approvals: number; failed: number; reminders_due: number }
