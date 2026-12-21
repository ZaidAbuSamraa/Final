"use client";

import Link from "next/link";
import { useState } from "react";
import { api } from "@/lib/api";
import { dateTime, label } from "@/lib/format";
import { notifyDataChanged, useReviewer } from "@/lib/reviewer";
import type { Lead, TeamMember } from "@/lib/types";

export const LEAD_STATUSES = ["new", "contacted", "qualified", "proposal", "won", "lost"];

export function ReminderRow({ r, onDone }: { r: Lead["reminders"][number]; onDone: () => void }) {
  const reviewer = useReviewer();
  const [error, setError] = useState<string | null>(null);
  const open = r.status === "pending" || r.status === "due";
  const act = (a: "done" | "snooze" | "cancel") =>
    api.reminderAction(r.id, reviewer, a).then(() => { notifyDataChanged(); onDone(); }).catch((e) => setError(e.message));
  return (
    <li className={`reminder ${r.status}`}>
      <div className="row tight">
        <span className={`badge ${r.status === "due" ? "warn" : r.status === "done" ? "ok" : ""}`}>{r.status === "due" ? "due now" : r.status}</span>
        <span className="small">{r.note}</span>
      </div>
      <div className="small muted">due {dateTime(r.due_at)}{r.completed_by ? ` · ${r.status} by ${r.completed_by}` : ""}</div>
      {open && (
        <div className="row tight">
          <button className="sm" disabled={!reviewer} onClick={() => act("done")}>Done</button>
          <button className="sm" disabled={!reviewer} onClick={() => act("snooze")}>Snooze 1 h</button>
          <button className="sm" disabled={!reviewer} onClick={() => act("cancel")}>Cancel</button>
        </div>
      )}
      {error && <div className="small err-text">{error}</div>}
    </li>
  );
}

export function LeadPanel({ lead, team, onDone, showLink }: { lead: Lead; team: TeamMember[]; onDone: () => void; showLink?: boolean }) {
  const reviewer = useReviewer();
  const [minutes, setMinutes] = useState(1);
  const [note, setNote] = useState("Follow up on the quote");
  const [error, setError] = useState<string | null>(null);
  const run = (fn: () => Promise<unknown>) => fn().then(() => { notifyDataChanged(); onDone(); setError(null); }).catch((e) => setError(e.message));

  return (
    <div className="card">
      <div className="card-head">
        <h2>Lead</h2>
        <span className="badge accent">score {lead.score}</span>
      </div>
      <dl className="kv">
        <dt>Customer</dt><dd>{lead.customer.name}{lead.customer.company ? ` · ${lead.customer.company}` : ""}</dd>
        <dt>Interest</dt><dd>{lead.interest ?? "—"}{lead.quantity ? ` · qty ${lead.quantity}` : ""}</dd>
        <dt>Status</dt><dd>
          <select value={lead.status} disabled={!reviewer} onChange={(e) => run(() => api.updateLead(lead.id, { reviewer, status: e.target.value }))}>
            {LEAD_STATUSES.map((s) => <option key={s} value={s}>{label(s)}</option>)}
          </select>
        </dd>
        <dt>Owner</dt><dd>
          <select value={lead.assigned_to?.id ?? ""} disabled={!reviewer} onChange={(e) => run(() => api.updateLead(lead.id, { reviewer, assigned_to: e.target.value }))}>
            <option value="" disabled>unassigned</option>
            {team.filter((m) => m.role === "sales" || m.id === lead.assigned_to?.id).map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
          </select>
        </dd>
        {showLink && lead.conversation_id && <><dt>Conversation</dt><dd><Link href={`/conversations/${lead.conversation_id}`}>open →</Link></dd></>}
      </dl>
      <h3 className="mt">Follow-up reminders</h3>
      <ul className="reminders">{lead.reminders.map((r) => <ReminderRow key={r.id} r={r} onDone={onDone} />)}</ul>
      <div className="row tight">
        <input type="number" min={1} max={43200} value={minutes} onChange={(e) => setMinutes(Number(e.target.value))} style={{ width: 80 }} />
        <span className="small muted">min</span>
        <input value={note} onChange={(e) => setNote(e.target.value)} maxLength={300} style={{ flex: 1 }} />
        <button className="sm" disabled={!reviewer || minutes < 1} onClick={() => run(() => api.addReminder(lead.id, reviewer, minutes, note))}>Add reminder</button>
      </div>
      {error && <div className="small err-text">{error}</div>}
    </div>
  );
}
