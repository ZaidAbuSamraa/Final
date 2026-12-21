export function dateTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  return new Date(iso).toLocaleString("en-GB", { dateStyle: "medium", timeStyle: "short" });
}

export function timeAgo(iso: string | null | undefined): string {
  if (!iso) return "—";
  const s = Math.round((Date.now() - new Date(iso).getTime()) / 1000);
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  return `${Math.floor(s / 86400)} d ago`;
}

export function minutesLabel(m: number): string {
  const a = Math.abs(m);
  const txt = a < 60 ? `${a} min` : a < 1440 ? `${Math.floor(a / 60)} h ${a % 60} min` : `${Math.floor(a / 1440)} d ${Math.floor((a % 1440) / 60)} h`;
  return m < 0 ? `${txt} overdue` : `${txt} left`;
}

export function isArabic(text: string): boolean {
  return /[؀-ۿ]/.test(text);
}

export const label = (s: string | null | undefined) => (s ? s.replace(/_/g, " ") : "—");

export const CHANNEL_LABEL: Record<string, string> = {
  web_form: "Web form", email: "Email", whatsapp: "WhatsApp", telegram: "Telegram",
};

export const STATE_LABEL: Record<string, string> = {
  received: "Received", classified: "Classified", knowledge_retrieved: "Knowledge retrieved", crm_updated: "CRM updated",
  awaiting_approval: "Awaiting approval", escalated: "Escalated", approved: "Approved (sending)", sent: "Sent", failed: "Failed",
};

export function stateTone(state: string | null | undefined): string {
  switch (state) {
    case "sent": return "ok";
    case "awaiting_approval": return "accent";
    case "escalated": return "warn";
    case "failed": return "err";
    default: return "";
  }
}

export function priorityTone(p: string | null | undefined): string {
  return p === "high" ? "err" : p === "medium" ? "warn" : "";
}

export const CATEGORY_TONE: Record<string, string> = {
  sales_lead: "ok", product_inquiry: "accent", complaint: "err", support_request: "", other: "warn",
};
