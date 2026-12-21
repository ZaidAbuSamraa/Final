"use client";

import Link from "next/link";
import { use, useCallback, useEffect, useState } from "react";
import { CategoryBadge, ChannelBadge, PriorityBadge, ReasonList, SlaBadge, StateBadge } from "@/components/Badges";
import { DraftReview } from "@/components/DraftReview";
import { LeadPanel } from "@/components/LeadPanel";
import { Timeline } from "@/components/Timeline";
import { api } from "@/lib/api";
import { dateTime, isArabic, label } from "@/lib/format";
import { DATA_EVENT, notifyDataChanged, useReviewer } from "@/lib/reviewer";
import type { ConversationDetail, Meta, RunDetail } from "@/lib/types";

const BUSY_STATES = ["received", "classified", "knowledge_retrieved", "crm_updated", "approved"];

export default function ConversationPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const reviewer = useReviewer();
  const [conv, setConv] = useState<ConversationDetail | null>(null);
  const [meta, setMeta] = useState<Meta | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [tab, setTab] = useState<"timeline" | "ai" | "audit">("timeline");

  const load = useCallback(() => {
    api.conversation(id).then((c) => { setConv(c); setError(null); }).catch((e) => setError(e.message));
  }, [id]);

  useEffect(() => {
    load();
    api.meta().then(setMeta).catch(() => undefined);
    window.addEventListener(DATA_EVENT, load);
    return () => window.removeEventListener(DATA_EVENT, load);
  }, [load]);

  const running = conv?.runs.some((r) => BUSY_STATES.includes(r.state));
  useEffect(() => {
    if (!running) return;
    const t = setInterval(load, 1500);
    return () => clearInterval(t);
  }, [running, load]);

  if (error) return <div className="banner err">{error}</div>;
  if (!conv) return <div className="empty"><span className="spinner" /></div>;

  const run = conv.runs[conv.runs.length - 1];

  return (
    <div className="stack">
      <div className="row"><Link href="/" className="small">← Inbox</Link></div>
      <div className="card">
        <div className="card-head">
          <div>
            <h1>{conv.customer.name}{conv.customer.company ? <span className="muted"> · {conv.customer.company}</span> : null}</h1>
            <p className="muted small">
              {[conv.customer.email, conv.customer.phone, conv.customer.telegram].filter((x) => x !== "—").join(" · ")}
              {conv.customer.synthetic && " · synthetic record"}
            </p>
          </div>
          <div className="row tight">
            <ChannelBadge channel={conv.channel} />
            <StateBadge state={run?.state} />
            <CategoryBadge category={conv.category} />
            <PriorityBadge priority={conv.priority} />
            <SlaBadge sla={conv.sla} />
          </div>
        </div>
        <ConversationActions conv={conv} meta={meta} reviewer={reviewer} onDone={load} />
      </div>

      <div className="layout-side wide">
        <section className="stack">
          <div className="card">
            <h2>Conversation</h2>
            <div className="thread">
              {conv.messages.map((m) => (
                <div key={m.id} className={`bubble ${m.direction}`}>
                  {m.subject && <div className="small muted">Subject: {m.subject}</div>}
                  <pre dir={isArabic(m.body) ? "rtl" : "ltr"}>{m.body}</pre>
                  <div className="small muted">
                    {m.direction === "inbound" ? "Customer" : "Reply"} · {dateTime(m.created_at)}
                    {m.sandbox && <span className="badge" title="Sandbox mode: recorded but not delivered to a real account">sandbox, not delivered</span>}
                  </div>
                </div>
              ))}
            </div>
          </div>
          {conv.runs.slice().reverse().map((r) => <RunCard key={r.id} run={r} onDone={load} reviewer={reviewer} latest={r.id === run?.id} />)}
        </section>
        <aside className="stack">
          {conv.lead && <LeadPanel lead={conv.lead} team={meta?.team ?? []} onDone={load} />}
          <div className="card">
            <div className="tabs">
              {(["timeline", "ai", "audit"] as const).map((t) => (
                <button key={t} className={tab === t ? "active" : ""} onClick={() => setTab(t)}>
                  {t === "timeline" ? "Workflow" : t === "ai" ? "AI calls" : "Audit trail"}
                </button>
              ))}
            </div>
            {tab === "timeline" && conv.runs.map((r) => (
              <div key={r.id}>
                {conv.runs.length > 1 && <p className="small muted">Message {conv.runs.indexOf(r) + 1}</p>}
                <Timeline events={r.events} />
              </div>
            ))}
            {tab === "ai" && <LlmCalls runs={conv.runs} />}
            {tab === "audit" && (
              <ul className="audit">
                {conv.audit.map((a, i) => (
                  <li key={i}>
                    <span className="muted small">{dateTime(a.created_at)}</span> <strong>{a.actor}</strong> {label(a.action)}
                    {a.details && Object.keys(a.details).length > 0 && (
                      <details><summary className="small muted">details</summary><pre>{JSON.stringify(a.details, null, 2)}</pre></details>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </div>
        </aside>
      </div>
    </div>
  );
}

function ConversationActions({ conv, meta, reviewer, onDone }: { conv: ConversationDetail; meta: Meta | null; reviewer: string; onDone: () => void }) {
  const [error, setError] = useState<string | null>(null);
  const act = (fn: () => Promise<unknown>) => fn().then(() => { notifyDataChanged(); onDone(); }).catch((e) => setError(e.message));
  return (
    <div className="row">
      <label className="small muted">Assigned to{" "}
        <select value={conv.assigned_to?.id ?? ""} disabled={!reviewer} onChange={(e) => act(() => api.assign(conv.id, reviewer, e.target.value))}>
          <option value="" disabled>unassigned</option>
          {(meta?.team ?? []).map((m) => <option key={m.id} value={m.id}>{m.name} ({label(m.role)})</option>)}
        </select>
      </label>
      {conv.status === "open" && <button disabled={!reviewer} onClick={() => act(() => api.close(conv.id, reviewer))}>Close conversation</button>}
      {!reviewer && <span className="small warn-text">Set your reviewer name to act.</span>}
      {error && <span className="small err-text">{error}</span>}
    </div>
  );
}

function RunCard({ run, onDone, reviewer, latest }: { run: RunDetail; onDone: () => void; reviewer: string; latest: boolean }) {
  const [retryError, setRetryError] = useState<string | null>(null);
  const c = run.classification;
  const pending = run.drafts.filter((d) => d.status === "pending").slice(-1)[0] ?? null;
  const shown = pending ?? run.drafts.filter((d) => d.status === "approved").slice(-1)[0] ?? null;
  const rejected = run.drafts.filter((d) => d.status === "rejected");

  return (
    <div className={`card ${latest ? "" : "dim"}`}>
      <div className="card-head">
        <h2>AI handling {run.route && <span className="muted small">· route: {label(run.route)}</span>}</h2>
        <div className="row tight"><StateBadge state={run.state} /><ReasonList reasons={run.reasons} /></div>
      </div>

      {run.state === "failed" && (
        <div className="banner err">
          Step <strong>{run.failed_step}</strong> failed after {run.attempts[run.failed_step ?? ""] ?? 1} attempt(s): {run.error}
          <div className="row" style={{ marginTop: 8 }}>
            <button disabled={!reviewer} onClick={() => api.retry(run.id, reviewer).then(() => { notifyDataChanged(); onDone(); }).catch((e) => setRetryError(e.message))}>
              Retry from {run.failed_step}
            </button>
            {retryError && <span className="small">{retryError}</span>}
          </div>
        </div>
      )}

      {c && (
        <div className="grid-2">
          <dl className="kv">
            <dt>Category</dt><dd><CategoryBadge category={c.category} /> {label(c.intent)}</dd>
            <dt>Language</dt><dd>{c.language}</dd>
            <dt>Sentiment</dt><dd>{c.sentiment}</dd>
            <dt>Urgency</dt><dd>{c.urgency}</dd>
            <dt>Confidence</dt><dd>
              <div className="row tight"><div className="score-bar"><span style={{ width: `${c.confidence * 100}%` }} /></div>{(c.confidence * 100).toFixed(0)}%</div>
            </dd>
            <dt>Classified by</dt><dd>{c.generated_by === "llm" ? "LLM" : "rule fallback"}{c.llm_error && <span className="muted small"> ({c.llm_error.slice(0, 80)})</span>}</dd>
          </dl>
          <dl className="kv">
            <dt>Summary</dt><dd>{c.summary}</dd>
            {c.is_sensitive && <><dt>Sensitive</dt><dd className="err-text">{c.sensitive_reasons.map(label).join(", ")}</dd></>}
            {c.injection_suspected && <><dt>Security</dt><dd className="err-text">possible prompt injection</dd></>}
            {(c.entities.products?.length ?? 0) > 0 && <><dt>Products</dt><dd>{c.entities.products?.join(", ")}</dd></>}
            {c.entities.order_id && <><dt>Order</dt><dd>{c.entities.order_id}</dd></>}
            {c.entities.quantity && <><dt>Quantity</dt><dd>{c.entities.quantity}</dd></>}
          </dl>
        </div>
      )}

      {run.retrieved.length > 0 && (
        <details className="sources">
          <summary><strong>Knowledge used</strong> <span className="muted small">({run.retrieved.map((r) => `${r.id} ${(r.coverage * 100).toFixed(0)}%`).join(" · ")})</span></summary>
          {run.retrieved.map((r) => (
            <div key={r.id} className="source">
              <div className="row tight"><a href={`/knowledge#${r.id}`} target="_blank" rel="noreferrer"><strong>{r.id}</strong></a> {r.title_en} <span className="muted small">coverage {(r.coverage * 100).toFixed(0)}% · BM25 {r.score.toFixed(2)}</span></div>
              <p className="small muted">{r.body_en}</p>
            </div>
          ))}
        </details>
      )}

      {(pending || shown || run.state === "escalated" || run.state === "awaiting_approval") && (
        <DraftReview key={pending?.id ?? shown?.id ?? run.id} run={run} draft={pending ?? shown} onDone={onDone} />
      )}
      {rejected.length > 0 && (
        <details>
          <summary className="small muted">{rejected.length} rejected draft(s)</summary>
          {rejected.map((d) => (
            <div key={d.id} className="source">
              <div className="small muted">v{d.version} · {d.generated_by} · rejected {d.reviewed_by ? `by ${d.reviewed_by}` : "by grounding checks"}{d.review_note ? `: ${d.review_note}` : ""}</div>
              <pre dir={isArabic(d.body) ? "rtl" : "ltr"}>{d.body}</pre>
              {d.grounding_issues.length > 0 && <ul className="small">{d.grounding_issues.map((i) => <li key={i}>{i}</li>)}</ul>}
            </div>
          ))}
        </details>
      )}
      {run.outbound.map((o) => (
        <div key={o.id} className={`banner ${o.status === "sent" ? "ok" : o.status === "failed" ? "err" : "warn"} small`}>
          Outbound {o.channel} to {o.recipient}: <strong>{o.status}</strong>{o.sandbox ? " (sandbox, not delivered)" : ""} · approved by {o.approved_by} · {o.attempts} attempt(s)
          {o.error ? ` · ${o.error}` : ""}{o.sent_at ? ` · ${dateTime(o.sent_at)}` : ""}
        </div>
      ))}
    </div>
  );
}

function LlmCalls({ runs }: { runs: RunDetail[] }) {
  const calls = runs.flatMap((r) => r.llm_calls);
  if (!calls.length) return <p className="muted">No model calls (rule fallback or templates only).</p>;
  return (
    <div className="table-wrap">
      <table>
        <thead><tr><th>Purpose</th><th>Prompt</th><th className="num">Latency</th><th className="num">Tokens in/out</th><th className="num">Cost</th></tr></thead>
        <tbody>
          {calls.map((k, i) => (
            <tr key={i}>
              <td>{k.purpose} {k.ok ? "" : <span className="badge err" title={k.error ?? ""}>failed</span>}</td>
              <td><code>{k.prompt}</code><div className="small muted">{k.model}</div></td>
              <td className="num">{(k.latency_ms / 1000).toFixed(1)} s</td>
              <td className="num">{k.input_tokens}/{k.output_tokens}</td>
              <td className="num">{k.estimated_cost_usd === null ? "—" : `$${k.estimated_cost_usd.toFixed(5)}`}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
