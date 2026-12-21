"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { ChannelBadge, PriorityBadge, StateBadge } from "@/components/Badges";
import { api } from "@/lib/api";
import { STATE_LABEL, dateTime, label, timeAgo } from "@/lib/format";
import { DATA_EVENT, notifyDataChanged, useReviewer } from "@/lib/reviewer";
import type { WebhookDelivery, WorkflowRow } from "@/lib/types";

const STATES = ["received", "classified", "knowledge_retrieved", "crm_updated", "awaiting_approval", "escalated", "approved", "sent", "failed"];

export default function WorkflowsPage() {
  const reviewer = useReviewer();
  const [rows, setRows] = useState<WorkflowRow[] | null>(null);
  const [deliveries, setDeliveries] = useState<WebhookDelivery[]>([]);
  const [state, setState] = useState("");
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    Promise.all([api.workflows(state || undefined), api.webhookEvents()])
      .then(([w, d]) => { setRows(w); setDeliveries(d); setError(null); })
      .catch((e) => setError(e.message));
  }, [state]);

  useEffect(() => {
    load();
    const t = setInterval(load, 4000);
    window.addEventListener(DATA_EVENT, load);
    return () => { clearInterval(t); window.removeEventListener(DATA_EVENT, load); };
  }, [load]);

  const counts = (rows ?? []).reduce<Record<string, number>>((a, r) => ({ ...a, [r.state]: (a[r.state] ?? 0) + 1 }), {});

  async function retry(id: string) {
    try {
      await api.retry(id, reviewer);
      notifyDataChanged();
      load();
    } catch (e) {
      setError((e as Error).message);
    }
  }

  return (
    <div className="stack">
      <div className="card">
        <div className="card-head">
          <div>
            <h1>Workflow status</h1>
            <p className="muted small">receive → classify → retrieve knowledge → update CRM → draft → approve or escalate → send. Every state is persisted, so a restart resumes where it stopped.</p>
          </div>
          <select value={state} onChange={(e) => setState(e.target.value)}>
            <option value="">All states</option>
            {STATES.map((s) => <option key={s} value={s}>{STATE_LABEL[s]}</option>)}
          </select>
        </div>
        {!state && (
          <div className="state-strip">
            {STATES.map((s) => <button key={s} className="state-cell" onClick={() => setState(s)}><span className="stat">{counts[s] ?? 0}</span><span className="small muted">{STATE_LABEL[s]}</span></button>)}
          </div>
        )}
        {error && <div className="banner err">{error}</div>}
        {rows === null ? <div className="empty"><span className="spinner" /></div> : (
          <div className="table-wrap">
            <table>
              <thead><tr><th>Received</th><th>Message</th><th>State</th><th>Category</th><th>Route / reasons</th><th className="num">Retries</th><th>Last step</th><th></th></tr></thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={r.id}>
                    <td className="nowrap small">{timeAgo(r.created_at)}</td>
                    <td><Link href={`/conversations/${r.conversation_id}`}>{r.message_preview.slice(0, 70)}</Link> <ChannelBadge channel={r.channel} /></td>
                    <td><StateBadge state={r.state} /> <PriorityBadge priority={r.priority} /></td>
                    <td className="small">{label(r.category)}{r.classified_by === "rules" && <span className="badge" title="LLM unavailable: rule classifier">rules</span>}</td>
                    <td className="small">{r.route ? label(r.route) : "—"}{r.reasons.length > 0 && <div className="muted">{r.reasons.map(label).join(", ")}</div>}</td>
                    <td className="num">{r.retries}</td>
                    <td className="small">
                      {r.last_event ? `${label(r.last_event.step)} (${r.last_event.status})` : "—"}
                      {r.state === "failed" && <div className="err-text">{r.failed_step}: {r.error}</div>}
                    </td>
                    <td>{r.state === "failed" && <button className="sm" disabled={!reviewer} onClick={() => retry(r.id)}>Retry</button>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
      <div className="card">
        <div className="card-head">
          <h2>Webhook deliveries</h2>
          <span className="muted small">Idempotency key is unique; redeliveries are counted and ignored.</span>
        </div>
        <div className="table-wrap">
          <table>
            <thead><tr><th>Received</th><th>Channel</th><th>Idempotency key</th><th>Source</th><th>Signature</th><th className="num">Duplicates ignored</th></tr></thead>
            <tbody>
              {deliveries.map((d) => (
                <tr key={d.id}>
                  <td className="small nowrap">{dateTime(d.received_at)}</td>
                  <td>{label(d.channel)}</td>
                  <td><code>{d.idempotency_key}</code></td>
                  <td className="small">{label(d.source)}</td>
                  <td>{d.signature_checked ? <span className="badge ok">verified</span> : <span className="badge">n/a</span>}</td>
                  <td className="num">{d.duplicate_count > 0 ? <span className="badge warn">{d.duplicate_count}</span> : 0}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
