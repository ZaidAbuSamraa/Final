"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { LEAD_STATUSES, LeadPanel, ReminderRow } from "@/components/LeadPanel";
import { api } from "@/lib/api";
import { label, timeAgo } from "@/lib/format";
import { DATA_EVENT, notifyDataChanged } from "@/lib/reviewer";
import type { Lead, Meta, Reminder } from "@/lib/types";

type ReminderWithLead = Awaited<ReturnType<typeof api.reminders>>[number];

export default function LeadsPage() {
  const [leads, setLeads] = useState<Lead[] | null>(null);
  const [reminders, setReminders] = useState<ReminderWithLead[]>([]);
  const [meta, setMeta] = useState<Meta | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [schedulerMsg, setSchedulerMsg] = useState<string | null>(null);

  const load = useCallback(() => {
    Promise.all([api.leads(), api.reminders()])
      .then(([l, r]) => { setLeads(l); setReminders(r); setError(null); })
      .catch((e) => setError(e.message));
  }, []);

  useEffect(() => {
    load();
    api.meta().then(setMeta).catch(() => undefined);
    const t = setInterval(load, 10_000);
    window.addEventListener(DATA_EVENT, load);
    return () => { clearInterval(t); window.removeEventListener(DATA_EVENT, load); };
  }, [load]);

  async function runScheduler() {
    const r = await api.runScheduler();
    setSchedulerMsg(r.reminders_due.length ? `${r.reminders_due.length} reminder(s) became due.` : "No reminders were due.");
    notifyDataChanged();
    load();
  }

  const current = leads?.find((l) => l.id === selected) ?? null;
  const open = reminders.filter((r) => r.status === "due" || r.status === "pending");

  return (
    <div className="stack">
      <div className="card">
        <div className="card-head">
          <div>
            <h1>Lead pipeline</h1>
            <p className="muted small">Sales leads are created automatically from classified messages, assigned to the least-loaded sales rep, and get a follow-up reminder.</p>
          </div>
          <span className="muted small">{leads?.length ?? 0} leads</span>
        </div>
        {error && <div className="banner err">{error}</div>}
        <div className="pipeline">
          {LEAD_STATUSES.map((s) => {
            const col = (leads ?? []).filter((l) => l.status === s);
            return (
              <div key={s} className="column">
                <div className="column-head">{label(s)} <span className="muted">{col.length}</span></div>
                {col.map((l) => (
                  <button key={l.id} className={`lead-card ${selected === l.id ? "selected" : ""}`} onClick={() => setSelected(l.id)}>
                    <strong>{l.customer.name}</strong>
                    {l.customer.company && <span className="small muted">{l.customer.company}</span>}
                    <span className="small">{l.interest ?? "—"}{l.quantity ? ` · qty ${l.quantity}` : ""}</span>
                    <span className="row tight small">
                      <span className="badge accent">score {l.score}</span>
                      {l.reminders.some((r) => r.status === "due") && <span className="badge warn">follow-up due</span>}
                      <span className="muted">{l.assigned_to?.name ?? "unassigned"}</span>
                    </span>
                  </button>
                ))}
              </div>
            );
          })}
        </div>
      </div>
      <div className="layout-side">
        <div className="card">
          <div className="card-head">
            <h2>Follow-up reminders</h2>
            <div className="row tight">
              <button className="sm" onClick={runScheduler} title="The scheduler also runs automatically every SCHEDULER_INTERVAL_S">Run scheduler now</button>
            </div>
          </div>
          {schedulerMsg && <p className="small muted">{schedulerMsg}</p>}
          {open.length === 0 ? <p className="muted">No open reminders.</p> : (
            <ul className="reminders">
              {open.map((r) => (
                <div key={r.id}>
                  <div className="small">
                    <strong>{r.lead.customer}</strong> · {r.lead.interest ?? "lead"} · {r.lead.assigned_to?.name ?? "unassigned"}
                    {r.lead.conversation_id && <> · <Link href={`/conversations/${r.lead.conversation_id}`}>conversation</Link></>}
                    {r.notified_at && <span className="muted"> · due since {timeAgo(r.notified_at)}</span>}
                  </div>
                  <ReminderRow r={r as Reminder} onDone={load} />
                </div>
              ))}
            </ul>
          )}
        </div>
        <div>
          {current ? <LeadPanel lead={current} team={meta?.team ?? []} onDone={load} showLink /> : (
            <div className="card muted">Select a lead to change its status, owner or reminders.</div>
          )}
        </div>
      </div>
    </div>
  );
}
