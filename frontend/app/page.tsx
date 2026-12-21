"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { CategoryBadge, ChannelBadge, PriorityBadge, SlaBadge, StateBadge } from "@/components/Badges";
import { TestInbox } from "@/components/TestInbox";
import { api } from "@/lib/api";
import { CHANNEL_LABEL, isArabic, label, timeAgo } from "@/lib/format";
import { DATA_EVENT } from "@/lib/reviewer";
import type { ConversationSummary, Meta } from "@/lib/types";

const PAGE = 25;

export default function InboxPage() {
  const [meta, setMeta] = useState<Meta | null>(null);
  const [items, setItems] = useState<ConversationSummary[]>([]);
  const [total, setTotal] = useState(0);
  const [filters, setFilters] = useState({ status: "open", category: "", channel: "", priority: "", state: "", q: "" });
  const [offset, setOffset] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const load = useCallback(() => {
    api.conversations({ ...filters, limit: PAGE, offset })
      .then((r) => { setItems(r.items); setTotal(r.total); setError(null); })
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false));
  }, [filters, offset]);

  useEffect(() => {
    api.meta().then(setMeta).catch(() => undefined);
  }, []);

  useEffect(() => {
    load();
    const t = setInterval(load, 4000); // workflows run in the background; keep the list fresh
    window.addEventListener(DATA_EVENT, load);
    return () => { clearInterval(t); window.removeEventListener(DATA_EVENT, load); };
  }, [load]);

  const set = (k: keyof typeof filters, v: string) => { setOffset(0); setFilters((f) => ({ ...f, [k]: v })); };

  return (
    <div className="layout-side">
      <section className="stack">
        <div className="card">
          <div className="card-head">
            <h1>Inbox</h1>
            <span className="muted small">{total} conversation{total === 1 ? "" : "s"}</span>
          </div>
          <div className="filters">
            <input placeholder="Search messages or customers" value={filters.q} onChange={(e) => set("q", e.target.value)} maxLength={100} />
            <select value={filters.status} onChange={(e) => set("status", e.target.value)}>
              <option value="">Any status</option><option value="open">Open</option><option value="closed">Closed</option>
            </select>
            <select value={filters.category} onChange={(e) => set("category", e.target.value)}>
              <option value="">Any category</option>
              {(meta?.categories ?? []).map((c) => <option key={c} value={c}>{label(c)}</option>)}
            </select>
            <select value={filters.channel} onChange={(e) => set("channel", e.target.value)}>
              <option value="">Any channel</option>
              {(meta?.channels ?? []).map((c) => <option key={c} value={c}>{CHANNEL_LABEL[c]}</option>)}
            </select>
            <select value={filters.priority} onChange={(e) => set("priority", e.target.value)}>
              <option value="">Any priority</option><option value="high">High</option><option value="medium">Medium</option><option value="low">Low</option>
            </select>
            <select value={filters.state} onChange={(e) => set("state", e.target.value)}>
              <option value="">Any workflow state</option>
              {["awaiting_approval", "escalated", "sent", "failed"].map((s) => <option key={s} value={s}>{label(s)}</option>)}
            </select>
          </div>
          {error && <div className="banner err">{error}</div>}
          {loading ? <div className="empty"><span className="spinner" /></div> : items.length === 0 ? (
            <div className="empty">No conversations yet. Send a message from the test inbox →</div>
          ) : (
            <ul className="conv-list">
              {items.map((c) => (
                <li key={c.id}>
                  <Link href={`/conversations/${c.id}`} className="conv">
                    <div className="row tight">
                      <strong>{c.customer.name}</strong>
                      {c.customer.company && <span className="muted small">{c.customer.company}</span>}
                      <ChannelBadge channel={c.channel} />
                      <span className="muted small push">{timeAgo(c.last_message_at)}</span>
                    </div>
                    {c.last_message && (
                      <p className="preview" dir={isArabic(c.last_message.body) ? "rtl" : "ltr"}>
                        {c.last_message.direction === "outbound" && <span className="muted">You: </span>}{c.last_message.body}
                      </p>
                    )}
                    <div className="row tight">
                      <StateBadge state={c.latest_run?.state} />
                      <CategoryBadge category={c.category} />
                      <PriorityBadge priority={c.priority} />
                      <SlaBadge sla={c.sla} />
                      {c.classification?.generated_by === "rules" && <span className="badge" title="The LLM was unavailable; the rule classifier was used">rules</span>}
                      {c.assigned_to && <span className="muted small">→ {c.assigned_to.name}</span>}
                      {c.status === "closed" && <span className="badge">closed</span>}
                    </div>
                  </Link>
                </li>
              ))}
            </ul>
          )}
          {total > PAGE && (
            <div className="row">
              <button disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE))}>← Newer</button>
              <span className="muted small">{offset + 1}–{Math.min(offset + PAGE, total)} of {total}</span>
              <button disabled={offset + PAGE >= total} onClick={() => setOffset(offset + PAGE)}>Older →</button>
            </div>
          )}
        </div>
      </section>
      <aside className="stack">
        <TestInbox failurePoints={meta?.failure_points ?? []} onSent={load} />
        {meta && (
          <div className="card small">
            <h3>Channels</h3>
            <dl className="kv">
              <dt>Webhooks</dt><dd>{meta.webhook_signing ? "HMAC-signed (WEBHOOK_SECRET set)" : "unsigned (local dev only)"}</dd>
              <dt>Telegram</dt><dd>{meta.integrations.telegram.configured ? `bot connected${meta.integrations.telegram.polling ? " (polling)" : ""}` : "not configured"}</dd>
              <dt>Email</dt><dd>{meta.integrations.email}</dd>
              <dt>WhatsApp</dt><dd>{meta.integrations.whatsapp}</dd>
              <dt>Outbound</dt><dd>{meta.outbound_mode === "sandbox" ? "sandbox: approved replies are recorded, never delivered" : "live (Telegram only)"}</dd>
            </dl>
          </div>
        )}
      </aside>
    </div>
  );
}
