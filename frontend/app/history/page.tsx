"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { api } from "@/lib/api";
import { dateTime, statusLabel } from "@/lib/format";
import type { HistoryItem } from "@/lib/types";

const PAGE = 20;
const STATUS_CLASS: Record<string, string> = {
  completed: "ok", completed_with_warnings: "warn", no_match: "warn", needs_clarification: "warn", failed: "err",
};
const CATEGORIES = ["laptops", "smartphones", "tablets", "headphones", "monitors", "smartwatches", "cameras", "accessories", "other"];

export default function HistoryPage() {
  const [filters, setFilters] = useState({ q: "", status: "", language: "", category: "" });
  const [offset, setOffset] = useState(0);
  const [data, setData] = useState<{ total: number; items: HistoryItem[] } | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    api.listSearches({ ...filters, limit: String(PAGE), offset: String(offset) })
      .then((d) => { setData(d); setError(null); })
      .catch((e) => setError(e.message));
  }, [filters, offset]);

  useEffect(() => {
    const t = setTimeout(load, 250); // debounce typing in the text filter
    return () => clearTimeout(t);
  }, [load]);

  function set<K extends keyof typeof filters>(k: K, v: string) {
    setOffset(0);
    setFilters((f) => ({ ...f, [k]: v }));
  }

  async function remove(id: string) {
    if (!confirm("Delete this search and its stored results permanently?")) return;
    await api.deleteSearch(id).catch((e) => setError(e.message));
    load();
  }

  return (
    <div className="card">
      <div className="card-head">
        <h1>Search history</h1>
        <span className="muted small">{data ? `${data.total} searches` : ""}</span>
      </div>
      <div className="row small" style={{ marginBottom: 12 }}>
        <input placeholder="Filter by query or top product…" value={filters.q} onChange={(e) => set("q", e.target.value)} dir="auto" style={{ minWidth: 240 }} />
        <select value={filters.status} onChange={(e) => set("status", e.target.value)}>
          <option value="">All statuses</option>
          {Object.entries(statusLabel).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select>
        <select value={filters.language} onChange={(e) => set("language", e.target.value)}>
          <option value="">All languages</option><option value="ar">Arabic</option><option value="en">English</option><option value="mixed">Mixed</option>
        </select>
        <select value={filters.category} onChange={(e) => set("category", e.target.value)}>
          <option value="">All categories</option>
          {CATEGORIES.map((c) => <option key={c} value={c}>{c}</option>)}
        </select>
      </div>
      {error && <div className="banner err">{error}</div>}
      {data && data.items.length === 0 && <div className="empty">No searches yet. <Link href="/">Run one</Link>.</div>}
      {data && data.items.length > 0 && (
        <div className="table-wrap">
          <table>
            <thead>
              <tr><th>When</th><th>Query</th><th>Status</th><th>Lang</th><th>Category</th><th className="num">Results</th><th>Top product</th><th className="num">Time</th><th /></tr>
            </thead>
            <tbody>
              {data.items.map((s) => (
                <tr key={s.id}>
                  <td className="small" style={{ whiteSpace: "nowrap" }}>{dateTime(s.created_at)}</td>
                  <td dir="auto"><Link href={`/searches/${s.id}`}>{s.query}</Link></td>
                  <td><span className={`badge ${STATUS_CLASS[s.status]}`}>{statusLabel[s.status]}</span>
                    {s.warnings > 0 && <div className="small muted">{s.warnings} warning{s.warnings > 1 ? "s" : ""}</div>}</td>
                  <td>{s.language ?? "—"}</td>
                  <td>{s.category ?? "—"}</td>
                  <td className="num">{s.result_count}</td>
                  <td className="small">{s.top_product ?? "—"}</td>
                  <td className="num small">{(s.duration_ms / 1000).toFixed(1)}s</td>
                  <td><button className="small" onClick={() => remove(s.id)} title="Delete">✕</button></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {data && data.total > PAGE && (
        <div className="row" style={{ marginTop: 12, justifyContent: "flex-end" }}>
          <button disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE))}>Previous</button>
          <span className="small muted">{offset + 1}–{Math.min(offset + PAGE, data.total)} of {data.total}</span>
          <button disabled={offset + PAGE >= data.total} onClick={() => setOffset(offset + PAGE)}>Next</button>
        </div>
      )}
    </div>
  );
}
