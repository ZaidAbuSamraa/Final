"use client";

import type { SearchResult } from "@/lib/types";

const SOURCE_NAMES: Record<string, string> = {
  llm: "LLM", catalog: "Seeded catalog", external_api: "DummyJSON API", fx_api: "Exchange rates",
};

function sourceBadge(status: string) {
  const cls = status === "ok" ? "ok" : status === "error" ? "err" : status === "not_configured" ? "warn" : "";
  return <span className={`badge ${cls}`}>{status.replace("_", " ")}</span>;
}

export function RequestCard({ result }: { result: SearchResult }) {
  const r = result.request;
  return (
    <div className="card">
      <div className="card-head">
        <h2>Structured request</h2>
        <span className="small muted">validated JSON from intent extraction</span>
      </div>
      {r ? (
        <dl className="kv">
          <dt>Language</dt><dd>{r.language}</dd>
          <dt>Category</dt><dd>{r.category ?? <span className="muted">not specified</span>}</dd>
          <dt>Keywords</dt><dd>{r.keywords.join(", ") || "—"}</dd>
          {r.brands.length > 0 && <><dt>Brands</dt><dd>{r.brands.join(", ")}</dd></>}
          <dt>Budget</dt>
          <dd>
            {r.budget_min === null && r.budget_max === null ? <span className="muted">none</span> : (
              <>{r.budget_min ?? "…"} – {r.budget_max ?? "…"} {r.currency}{r.budget_is_approximate && <span className="badge" style={{ marginLeft: 6 }}>approx.</span>}</>
            )}
          </dd>
          <dt>Prices shown in</dt><dd>{result.target_currency}</dd>
          <dt>Specs</dt>
          <dd>{r.specs.length ? r.specs.map((s) => <code key={s.name} style={{ marginRight: 8 }}>{s.name} {s.operator} {s.value}</code>) : "—"}</dd>
          {r.must_be_in_stock && <><dt>Stock</dt><dd>must be in stock</dd></>}
          {r.ambiguities.length > 0 && <><dt>Ambiguities</dt><dd>{r.ambiguities.map((a) => <div key={a} className="badge warn" style={{ marginRight: 4 }}>{a}</div>)}</dd></>}
          {r.assumptions.length > 0 && <><dt>Assumptions</dt><dd className="small">{r.assumptions.join(" · ")}</dd></>}
        </dl>
      ) : <div className="muted">No request was extracted.</div>}
      <h3 style={{ marginTop: 16 }}>Data sources</h3>
      <div className="row small" style={{ marginTop: 6 }}>
        {Object.entries(result.sources_status).map(([k, v]) => (
          <span key={k} className="row" style={{ gap: 4 }}>{SOURCE_NAMES[k] ?? k} {sourceBadge(v)}</span>
        ))}
      </div>
      {r && (
        <details style={{ marginTop: 12 }}>
          <summary className="small muted" style={{ cursor: "pointer" }}>Raw JSON</summary>
          <pre style={{ background: "var(--surface-2)", padding: 8, borderRadius: 6, marginTop: 6 }}>{JSON.stringify(r, null, 2)}</pre>
        </details>
      )}
    </div>
  );
}
