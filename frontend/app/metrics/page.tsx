"use client";

import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { label } from "@/lib/format";
import type { Meta } from "@/lib/types";

/* eslint-disable @typescript-eslint/no-explicit-any */
function Bars({ data, total }: { data: Record<string, number>; total?: number }) {
  const entries = Object.entries(data ?? {}).sort((a, b) => b[1] - a[1]);
  const max = total ?? Math.max(1, ...entries.map(([, v]) => v));
  if (!entries.length) return <p className="muted small">No data yet.</p>;
  return (
    <ul className="bars">
      {entries.map(([k, v]) => (
        <li key={k}>
          <span className="small">{label(k)}</span>
          <div className="score-bar"><span style={{ width: `${(v / max) * 100}%` }} /></div>
          <span className="small num">{v}</span>
        </li>
      ))}
    </ul>
  );
}

function Stat({ value, label: l, hint }: { value: string | number; label: string; hint?: string }) {
  return <div className="card stat-card" title={hint}><div className="stat">{value}</div><div className="muted small">{l}</div></div>;
}

export default function MetricsPage() {
  const [m, setM] = useState<Record<string, any> | null>(null);
  const [meta, setMeta] = useState<Meta | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const load = () => api.metrics().then(setM).catch((e) => setError(e.message));
    load();
    api.meta().then(setMeta).catch(() => undefined);
    const t = setInterval(load, 10_000);
    return () => clearInterval(t);
  }, []);

  if (error) return <div className="banner err">{error}</div>;
  if (!m) return <div className="empty"><span className="spinner" /></div>;

  const pct = (v: number | null | undefined) => (v === null || v === undefined ? "—" : `${(v * 100).toFixed(0)}%`);
  const mins = (v: number | null) => (v === null ? "—" : v < 1 ? `${(v * 60).toFixed(0)} s` : `${v.toFixed(1)} min`);
  const llm = Object.entries(m.llm as Record<string, any>);
  const totalCost = llm.reduce((a, [, v]) => (v.estimated_cost_usd === null || a === null ? null : a + v.estimated_cost_usd), 0 as number | null);

  return (
    <div className="stack">
      <h1>Performance</h1>
      <div className="stat-grid">
        <Stat value={m.messages} label="Inbound messages" />
        <Stat value={m.open_conversations} label="Open conversations" />
        <Stat value={pct(m.escalation_rate)} label="Escalated to a human" />
        <Stat value={m.review.approved_as_is} label="AI drafts approved as is" hint="Approved without edits" />
        <Stat value={m.review.approved_after_edit} label="Approved after edit" />
        <Stat value={m.review.rejected} label="Drafts rejected" />
        <Stat value={mins(m.avg_minutes_to_draft)} label="Avg. time to draft" hint="From receipt to a draft in the approval queue" />
        <Stat value={mins(m.avg_minutes_to_reply)} label="Avg. time to reply" hint="From receipt to the approved reply being sent" />
        <Stat value={`${m.sla.breached}/${m.sla.with_sla}`} label="SLA breaches" />
        <Stat value={m.duplicates_ignored} label="Duplicate webhooks ignored" />
        <Stat value={m.failed_runs} label="Failed workflows" />
        <Stat value={m.reminders_due} label="Follow-ups due" />
      </div>
      <div className="grid-3">
        <div className="card"><h2>Categories</h2><Bars data={m.by_category} /></div>
        <div className="card"><h2>Workflow states</h2><Bars data={m.by_state} /></div>
        <div className="card"><h2>Escalation reasons</h2><Bars data={m.escalation_reasons} /></div>
        <div className="card"><h2>Languages</h2><Bars data={m.by_language} /></div>
        <div className="card"><h2>Classified by</h2><Bars data={m.classified_by} /><p className="small muted">“rules” = LLM unavailable, deterministic fallback used.</p></div>
        <div className="card"><h2>Lead pipeline</h2><Bars data={m.leads} /></div>
      </div>
      <div className="card">
        <div className="card-head">
          <h2>AI usage</h2>
          <span className="muted small">{meta ? `${meta.llm.provider} · ${meta.llm.model}` : ""} · est. total {totalCost === null ? "unknown" : `$${totalCost.toFixed(4)}`}</span>
        </div>
        {llm.length === 0 ? <p className="muted">No model calls yet.</p> : (
          <div className="table-wrap">
            <table>
              <thead><tr><th>Purpose</th><th className="num">Calls</th><th className="num">Success</th><th className="num">Tokens in</th><th className="num">Tokens out</th><th className="num">Avg latency</th><th className="num">Est. cost</th></tr></thead>
              <tbody>
                {llm.map(([k, v]) => (
                  <tr key={k}>
                    <td>{k}</td><td className="num">{v.calls}</td><td className="num">{pct(v.success_rate)}</td>
                    <td className="num">{v.input_tokens.toLocaleString()}</td><td className="num">{v.output_tokens.toLocaleString()}</td>
                    <td className="num">{(v.avg_latency_ms / 1000).toFixed(1)} s</td>
                    <td className="num">{v.estimated_cost_usd === null ? "—" : `$${v.estimated_cost_usd.toFixed(4)}`}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {meta && <p className="small muted">Prompt versions: {Object.entries(meta.prompts).map(([n, v]) => `${n}@${v}`).join(" · ")}</p>}
      </div>
      {meta && (
        <div className="card">
          <h2>Routing policy</h2>
          <p className="small muted">The model classifies and drafts; these deterministic rules decide what happens. Thresholds: {Object.entries(meta.thresholds).map(([k, v]) => `${k} = ${typeof v === "object" ? JSON.stringify(v) : v}`).join(" · ")}</p>
          <div className="table-wrap">
            <table>
              <thead><tr><th>Rule</th><th>When</th><th>Effect</th></tr></thead>
              <tbody>{meta.policy.map((p) => <tr key={p.rule}><td><code>{p.rule}</code></td><td>{p.when}</td><td>{p.effect}</td></tr>)}</tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}
