"use client";

import { useEffect, useState } from "react";
import { ErrorBanner } from "@/components/Badges";
import { api } from "@/lib/api";
import { message, percent, seconds, usd, words } from "@/lib/format";
import type { Meta, Metrics } from "@/lib/types";

export default function MetricsPage() {
  const [m, setMetrics] = useState<Metrics | null>(null);
  const [meta, setMeta] = useState<Meta | null>(null);
  const [error, setError] = useState("");
  useEffect(() => { Promise.all([api.metrics(), api.meta()]).then(([a, b]) => { setMetrics(a); setMeta(b); }).catch((e) => setError(message(e))); }, []);
  if (!m || !meta) return error ? <ErrorBanner error={error} /> : <div className="empty"><span className="spinner" /></div>;

  const campaigns = Object.values(m.campaigns).reduce((a, b) => a + b, 0);
  const stats: [string, string, string][] = [
    ["Campaigns", String(campaigns), `${m.campaigns.approved ?? 0} approved, ${m.campaigns.failed ?? 0} failed`],
    ["Content items", String(m.items.total), `${m.items.approved} approved, ${m.items.rejected} rejected`],
    ["Clean first drafts", percent(m.quality.first_draft_clean_rate), "no blocking issue before revision"],
    ["Clean now", percent(m.quality.current_clean_rate), "after revision and edits"],
    ["Model calls", String(m.usage.calls), `${m.usage.failed} failed, ${m.usage.rate_limit_waits} rate-limit waits`],
    ["Estimated cost", usd(m.usage.estimated_cost_usd), `${(m.usage.input_tokens + m.usage.output_tokens).toLocaleString()} tokens at list price`],
  ];
  return (
    <div className="stack">
      <h1>Metrics</h1>
      <div className="stat-grid">{stats.map(([label, value, hint]) => <div key={label} className="card"><div className="muted small">{label}</div><div className="stat">{value}</div><div className="muted small">{hint}</div></div>)}</div>
      <div className="grid-2">
        <section className="card"><h2>What the first drafts got wrong</h2>
          {m.quality.top_issues.length === 0 && <p className="muted">Nothing recorded yet.</p>}
          <ul className="bars">{m.quality.top_issues.map(([code, n]) => <li key={code}><span>{words(code)}</span><span className="score-bar"><span style={{ width: `${(100 * n) / m.quality.top_issues[0][1]}%` }} /></span><span>{n}</span></li>)}</ul>
        </section>
        <section className="card"><h2>Average AI review score (of 5)</h2>
          <ul className="bars">{Object.entries(m.quality.average_scores).map(([k, v]) => <li key={k}><span>{words(k)}</span><span className="score-bar"><span style={{ width: `${v * 20}%` }} /></span><span>{v}</span></li>)}</ul>
          <p className="muted small mt">Scored by the model that did not write the text. It is a guide for reviewers, not proof of quality.</p>
        </section>
      </div>
      <section className="card"><h2>AI usage</h2>
        <div className="table-wrap mt"><table>
          <thead><tr><th>Purpose</th><th>Model</th><th className="num">Calls</th><th className="num">Failed</th><th className="num">Rate-limit waits</th><th className="num">Tokens in</th><th className="num">Tokens out</th><th className="num">Avg latency</th><th className="num">Est. cost</th></tr></thead>
          <tbody>{m.usage_by_purpose.map((u) => <tr key={u.purpose + u.model}><td>{words(u.purpose)}</td><td>{u.model}</td><td className="num">{u.calls}</td><td className="num">{u.failed}</td><td className="num">{u.rate_limit_waits}</td><td className="num">{u.input_tokens.toLocaleString()}</td><td className="num">{u.output_tokens.toLocaleString()}</td><td className="num">{seconds(u.latency_ms / Math.max(1, u.calls - u.rate_limit_waits))}</td><td className="num">{u.cost_complete ? usd(u.estimated_cost_usd) : "unknown"}</td></tr>)}</tbody>
        </table></div>
      </section>
      <section className="card"><h2>Models and prompt versions</h2>
        <dl className="kv mt"><dt>English + analysis</dt><dd>{meta.models.english}</dd><dt>Arabic + plan</dt><dd>{meta.models.arabic}</dd><dt>Vision</dt><dd>{meta.models.vision}</dd><dt>Images</dt><dd>{meta.models.image.model}</dd>
          {Object.entries(meta.prompts).map(([k, v]) => <div key={k} style={{ display: "contents" }}><dt>{k}</dt><dd><code>{v}</code></dd></div>)}</dl>
      </section>
    </div>
  );
}
