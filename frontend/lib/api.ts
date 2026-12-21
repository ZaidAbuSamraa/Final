import type {
  ApprovalItem, ConversationDetail, ConversationSummary, Counters, KbArticle, Lead, Meta, Reminder, SampleMessage,
  WebhookDelivery, WorkflowRow,
} from "./types";

const BASE = "/api/backend";

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${BASE}/${path}`, { cache: "no-store", ...init });
  if (!res.ok) {
    let detail = `${res.status} ${res.statusText}`;
    try {
      const body = await res.json();
      if (typeof body.detail === "string") detail = body.detail;
      else if (Array.isArray(body.detail)) detail = body.detail.map((d: { loc?: string[]; msg: string }) => `${(d.loc ?? []).slice(1).join(".")}: ${d.msg}`).join("; ");
    } catch {
      /* non-JSON error body */
    }
    throw new ApiError(res.status, detail);
  }
  return res.json() as Promise<T>;
}

const send = (method: string, body: unknown): RequestInit => ({
  method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
});
const qs = (params: Record<string, string | number | undefined>) => {
  const s = new URLSearchParams(Object.entries(params).filter(([, v]) => v !== undefined && v !== "").map(([k, v]) => [k, String(v)])).toString();
  return s ? `?${s}` : "";
};

export interface IngestResult { duplicate: boolean; message_id: string; conversation_id: string; run_id: string; duplicate_count: number }

export const api = {
  health: () => request<{ status: string; llm: { provider: string; model: string } }>("health"),
  meta: () => request<Meta>("meta"),
  counters: () => request<Counters>("stats/counters"),
  metrics: () => request<Record<string, any>>("metrics"), // eslint-disable-line @typescript-eslint/no-explicit-any
  conversations: (params: Record<string, string | number | undefined>) =>
    request<{ total: number; items: ConversationSummary[] }>(`conversations${qs(params)}`),
  conversation: (id: string) => request<ConversationDetail>(`conversations/${id}`),
  assign: (id: string, reviewer: string, assigned_to: string) => request(`conversations/${id}/assign`, send("POST", { reviewer, assigned_to })),
  close: (id: string, reviewer: string) => request(`conversations/${id}/close`, send("POST", { reviewer })),
  approvals: () => request<ApprovalItem[]>("approvals"),
  approve: (draftId: string, reviewer: string, body?: string, note?: string) =>
    request<{ run_id: string }>(`drafts/${draftId}/approve`, send("POST", { reviewer, body: body || null, note: note || null })),
  reject: (draftId: string, reviewer: string, note: string) => request(`drafts/${draftId}/reject`, send("POST", { reviewer, note })),
  humanDraft: (runId: string, reviewer: string, body: string) => request<{ draft_id: string }>(`runs/${runId}/drafts`, send("POST", { reviewer, body })),
  retry: (runId: string, reviewer: string) => request<{ resumed_step: string }>(`runs/${runId}/retry`, send("POST", { reviewer })),
  workflows: (state?: string) => request<WorkflowRow[]>(`workflows${qs({ state })}`),
  webhookEvents: () => request<WebhookDelivery[]>("webhook-events"),
  samples: () => request<SampleMessage[]>("test-inbox/samples"),
  testInbox: (body: Record<string, unknown>) => request<IngestResult>("test-inbox", send("POST", body)),
  leads: () => request<Lead[]>("leads"),
  updateLead: (id: string, body: Record<string, unknown>) => request<Lead>(`leads/${id}`, send("PATCH", body)),
  addReminder: (leadId: string, reviewer: string, due_in_minutes: number, note: string) =>
    request<Reminder>(`leads/${leadId}/reminders`, send("POST", { reviewer, due_in_minutes, note })),
  reminderAction: (id: string, reviewer: string, action: "done" | "snooze" | "cancel", snooze_minutes = 60) =>
    request<Reminder>(`reminders/${id}`, send("POST", { reviewer, action, snooze_minutes })),
  reminders: (status?: string) => request<(Reminder & { lead: { id: string; status: string; interest: string | null; customer: string; assigned_to: { name: string } | null; conversation_id: string | null } })[]>(`reminders${qs({ status })}`),
  runScheduler: () => request<{ reminders_due: string[] }>("scheduler/run", send("POST", {})),
  kb: () => request<KbArticle[]>("kb"),
  kbSearch: (q: string) => request<{ id: string; title_en: string; title_ar: string; score: number; coverage: number }[]>(`kb/search${qs({ q })}`),
};
