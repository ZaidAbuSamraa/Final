"use client";

import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { statusLabel } from "@/lib/format";
import type { SearchStatus } from "@/lib/types";

interface Metrics {
  searches_total: number;
  avg_search_duration_ms: number;
  searches_by_status: Record<string, number>;
  llm_by_purpose: { purpose: string; calls: number; succeeded: number; input_tokens: number; output_tokens: number; estimated_cost_usd: number; avg_latency_ms: number }[];
}

export default function MetricsPage() {
  const [m, setM] = useState<Metrics | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    api.metrics().then((d) => setM(d as unknown as Metrics)).catch((e) => setError(e.message));
  }, []);

  if (error) return <div className="card"><div className="banner err">{error}</div></div>;
  if (!m) return <div className="card empty"><span className="spinner" /> Loading…</div>;

  const calls = m.llm_by_purpose.reduce((s, x) => s + x.calls, 0);
  const ok = m.llm_by_purpose.reduce((s, x) => s + x.succeeded, 0);
  const tokens = m.llm_by_purpose.reduce((s, x) => s + x.input_tokens + x.output_tokens, 0);
  const cost = m.llm_by_purpose.reduce((s, x) => s + x.estimated_cost_usd, 0);

  return (
    <div className="stack">
      <section className="grid-3" style={{ gridTemplateColumns: "repeat(4, 1fr)" }}>
        <div className="card"><div className="small muted">Searches</div><div className="stat">{m.searches_total}</div>
          <div className="small muted">avg {(m.avg_search_duration_ms / 1000).toFixed(1)}s each</div></div>
        <div className="card"><div className="small muted">LLM calls</div><div className="stat">{calls}</div>
          <div className="small muted">{calls ? Math.round((ok / calls) * 100) : 0}% succeeded</div></div>
        <div className="card"><div className="small muted">Tokens</div><div className="stat">{tokens.toLocaleString()}</div>
          <div className="small muted">input + output</div></div>
        <div className="card"><div className="small muted">Estimated cost</div><div className="stat">${cost.toFixed(4)}</div>
          <div className="small muted">list prices; free tiers/local = $0</div></div>
      </section>
      <section className="grid-2">
        <div className="card">
          <h2>LLM usage by purpose</h2>
          <div className="table-wrap" style={{ marginTop: 8 }}>
            <table>
              <thead><tr><th>Purpose</th><th className="num">Calls</th><th className="num">OK</th><th className="num">Tokens in</th><th className="num">Tokens out</th><th className="num">Avg latency</th><th className="num">Est. cost</th></tr></thead>
              <tbody>
                {m.llm_by_purpose.length === 0 && <tr><td colSpan={7} className="muted">No LLM calls recorded yet.</td></tr>}
                {m.llm_by_purpose.map((x) => (
                  <tr key={x.purpose}>
                    <td>{x.purpose}</td><td className="num">{x.calls}</td><td className="num">{x.succeeded}</td>
                    <td className="num">{x.input_tokens.toLocaleString()}</td><td className="num">{x.output_tokens.toLocaleString()}</td>
                    <td className="num">{x.avg_latency_ms} ms</td><td className="num">${x.estimated_cost_usd.toFixed(5)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
        <div className="card">
          <h2>Search outcomes</h2>
          <table style={{ marginTop: 8 }}>
            <tbody>
              {Object.entries(m.searches_by_status).map(([k, v]) => (
                <tr key={k}><td>{statusLabel[k as SearchStatus] ?? k}</td><td className="num">{v}</td></tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
