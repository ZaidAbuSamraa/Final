"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { CategoryBadge, ChannelBadge, PriorityBadge, ReasonList, SlaBadge, StateBadge } from "@/components/Badges";
import { DraftReview } from "@/components/DraftReview";
import { api } from "@/lib/api";
import { isArabic, label, timeAgo } from "@/lib/format";
import { DATA_EVENT } from "@/lib/reviewer";
import type { ApprovalItem } from "@/lib/types";

export default function ApprovalsPage() {
  const [items, setItems] = useState<ApprovalItem[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [view, setView] = useState<"all" | "awaiting_approval" | "escalated">("all");

  const load = useCallback(() => {
    api.approvals().then((r) => { setItems(r); setError(null); }).catch((e) => setError(e.message));
  }, []);

  useEffect(() => {
    load();
    const t = setInterval(load, 8000);
    window.addEventListener(DATA_EVENT, load);
    return () => { clearInterval(t); window.removeEventListener(DATA_EVENT, load); };
  }, [load]);

  const shown = (items ?? []).filter((i) => view === "all" || i.run.state === view);
  const count = (s: string) => (items ?? []).filter((i) => i.run.state === s).length;

  return (
    <div className="stack">
      <div className="card">
        <div className="card-head">
          <div>
            <h1>Approval queue</h1>
            <p className="muted small">Every reply waits here for a person. Escalated items need a human decision; high priority first.</p>
          </div>
          <div className="tabs flat">
            <button className={view === "all" ? "active" : ""} onClick={() => setView("all")}>All ({items?.length ?? 0})</button>
            <button className={view === "awaiting_approval" ? "active" : ""} onClick={() => setView("awaiting_approval")}>Ready to approve ({count("awaiting_approval")})</button>
            <button className={view === "escalated" ? "active" : ""} onClick={() => setView("escalated")}>Escalated ({count("escalated")})</button>
          </div>
        </div>
        {error && <div className="banner err">{error}</div>}
        {items === null ? <div className="empty"><span className="spinner" /></div> : shown.length === 0 && <div className="empty">Nothing to review 🎉</div>}
      </div>
      {shown.map((i) => (
        <div key={i.run.id} className={`card approval ${i.run.priority === "high" ? "urgent" : ""}`}>
          <div className="card-head">
            <div className="row tight">
              <Link href={`/conversations/${i.conversation_id}`}><strong>{i.customer.name}</strong></Link>
              <ChannelBadge channel={i.channel} />
              <StateBadge state={i.run.state} />
              <CategoryBadge category={i.classification?.category} />
              <PriorityBadge priority={i.run.priority} />
              <SlaBadge sla={i.sla} />
            </div>
            <span className="muted small">{timeAgo(i.message.created_at)}{i.assigned_to ? ` · ${i.assigned_to.name} (${label(i.assigned_to.role)})` : ""}</span>
          </div>
          <ReasonList reasons={i.run.reasons} />
          <div className="grid-2">
            <div>
              <h3>Customer wrote</h3>
              <pre className="quote" dir={isArabic(i.message.body) ? "rtl" : "ltr"}>{i.message.body}</pre>
              {i.classification && <p className="small muted">{i.classification.summary}</p>}
            </div>
            <DraftReview key={i.draft?.id ?? i.run.id} run={i.run} draft={i.draft} onDone={load} />
          </div>
        </div>
      ))}
    </div>
  );
}
