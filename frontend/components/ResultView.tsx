"use client";

import { useMemo, useState } from "react";
import Link from "next/link";
import { api } from "@/lib/api";
import { dateTime, money, productPrice, statusLabel } from "@/lib/format";
import type { ProductRecord, SearchResult } from "@/lib/types";
import { ProductsTable } from "./ProductsTable";
import { ComparisonMatrix } from "./ComparisonMatrix";
import { TraceTimeline } from "./TraceTimeline";
import { RequestCard } from "./RequestCard";

const STATUS_CLASS: Record<string, string> = {
  completed: "ok", completed_with_warnings: "warn", no_match: "warn", needs_clarification: "warn", failed: "err",
};

type Tab = "results" | "comparison" | "excluded" | "trace" | "llm";

export function ResultView({ result }: { result: SearchResult }) {
  const [tab, setTab] = useState<Tab>("results");
  const all = useMemo(() => [...result.products, ...result.excluded_products], [result]);
  const byKey = useMemo(() => Object.fromEntries(all.map((p) => [p.product_key, p])), [all]);
  const rec = result.recommendation;
  const recProduct = rec?.recommended_product_key ? byKey[rec.recommended_product_key] : undefined;
  const ar = result.request?.language === "ar";

  return (
    <div className="stack">
      <section className="card">
        <div className="card-head">
          <div style={{ minWidth: 0 }}>
            <div className="small muted"><Link href="/">← New search</Link> · {dateTime(result.created_at)} · {(result.duration_ms / 1000).toFixed(1)}s</div>
            <h1 dir="auto" style={{ marginTop: 4 }}>{result.query}</h1>
          </div>
          <div className="row">
            <span className={`badge ${STATUS_CLASS[result.status]}`}>{statusLabel[result.status]}</span>
            <a className="btn" href={api.exportUrl(result.id, "json")}>Export JSON</a>
            <a className="btn" href={api.exportUrl(result.id, "csv")}>Export CSV</a>
          </div>
        </div>

        {result.status === "needs_clarification" && result.request?.clarification_question && (
          <div className="banner warn" dir="auto">
            <strong>The agent needs more detail before searching:</strong> {result.request.clarification_question}
          </div>
        )}
        {result.status === "no_match" && (
          <div className="banner warn">No product satisfied every constraint. Nothing was invented. The excluded candidates and the reasons they were rejected are listed below.</div>
        )}
        {result.warnings.length > 0 && (
          <div className="banner warn" style={{ marginTop: 8 }}>
            <strong>{result.warnings.length} warning{result.warnings.length > 1 ? "s" : ""}</strong>
            <ul>{result.warnings.map((w, i) => <li key={i}>{w}</li>)}</ul>
          </div>
        )}
      </section>

      <section className="grid-2">
        {rec ? (
          <div className="card rec" dir={ar ? "rtl" : "ltr"}>
            <div className="card-head">
              <h2>{ar ? "التوصية" : "Recommendation"}</h2>
              <span className={`badge ${rec.generated_by === "llm" ? "accent" : ""}`}
                title={rec.grounding_issues.join("\n")}>
                {rec.generated_by === "llm" ? "AI-written · grounding checked" : "Template (deterministic)"}
              </span>
            </div>
            {recProduct && (
              <div style={{ marginBottom: 8 }}>
                <div className="rec-title">{recProduct.name}</div>
                <div className="row small muted">
                  <span>{productPrice(recProduct)}</span>
                  <span>· rank #{recProduct.rank} · score {recProduct.score?.toFixed(3)}</span>
                  {recProduct.sources.map((s) => <a key={s.url} href={s.url} target="_blank" rel="noreferrer">{s.source} ↗</a>)}
                </div>
              </div>
            )}
            <p style={{ marginTop: 0 }}>{rec.summary}</p>
            {rec.reasons.length > 0 && (
              <ul style={{ paddingInlineStart: 18 }}>
                {rec.reasons.map((r, i) => (
                  <li key={i}>
                    {r.text}{" "}
                    {r.evidence_product_keys.map((k) => (
                      <span key={k} className="badge" title={byKey[k]?.name ?? k} style={{ marginInlineStart: 4 }}>
                        {byKey[k] ? `#${byKey[k].rank ?? "–"} ${byKey[k].name.slice(0, 24)}` : k}
                      </span>
                    ))}
                  </li>
                ))}
              </ul>
            )}
            {rec.alternative_product_keys.length > 0 && (
              <p className="small">
                <strong>{ar ? "بدائل:" : "Alternatives:"}</strong>{" "}
                {rec.alternative_product_keys.map((k) => byKey[k] ? `${byKey[k].name} (${productPrice(byKey[k])})` : k).join(" · ")}
              </p>
            )}
            {rec.caveats.length > 0 && (
              <div className="banner warn small">
                <strong>{ar ? "ملاحظات على البيانات" : "Data caveats"}</strong>
                <ul>{rec.caveats.map((c, i) => <li key={i}>{c}</li>)}</ul>
              </div>
            )}
            {rec.grounding_issues.length > 0 && (
              <details className="small muted" style={{ marginTop: 8 }}>
                <summary>Why the AI text was replaced ({rec.grounding_issues.length})</summary>
                <ul>{rec.grounding_issues.map((g, i) => <li key={i}>{g}</li>)}</ul>
              </details>
            )}
          </div>
        ) : (
          <div className="card empty">No recommendation for this request.</div>
        )}
        <RequestCard result={result} />
      </section>

      <section className="card">
        <div className="tabs">
          {([
            ["results", `Ranked results (${result.products.length})`],
            ["comparison", "Comparison"],
            ["excluded", `Excluded (${result.excluded_products.length})`],
            ["trace", `Agent trace (${result.trace.length})`],
            ["llm", `LLM calls (${result.usage.calls})`],
          ] as [Tab, string][]).map(([k, label]) => (
            <button key={k} className={tab === k ? "active" : ""} onClick={() => setTab(k)}>{label}</button>
          ))}
        </div>
        {tab === "results" && <ProductsTable products={result.products} recommendedKey={rec?.recommended_product_key ?? null} />}
        {tab === "comparison" && <ComparisonMatrix products={result.products.slice(0, 5)} highlights={result.comparison?.highlights ?? {}} />}
        {tab === "excluded" && <ExcludedList products={result.excluded_products} />}
        {tab === "trace" && <TraceTimeline steps={result.trace} />}
        {tab === "llm" && <LLMCalls result={result} />}
      </section>
    </div>
  );
}

function ExcludedList({ products }: { products: ProductRecord[] }) {
  if (!products.length) return <div className="empty">Nothing was excluded.</div>;
  return (
    <div className="table-wrap">
      <table>
        <thead><tr><th>Product</th><th className="num">Price</th><th>Reason excluded</th><th>Source</th></tr></thead>
        <tbody>
          {products.map((p) => (
            <tr key={p.product_key}>
              <td dir="auto">{p.name}<div className="small muted">{p.brand}</div></td>
              <td className="num">{productPrice(p)}</td>
              <td>{p.exclusion_reason}</td>
              <td>{p.sources.map((s) => <div key={s.url}><a href={s.url} target="_blank" rel="noreferrer">{s.source}</a></div>)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function LLMCalls({ result }: { result: SearchResult }) {
  const u = result.usage;
  return (
    <div className="stack">
      <div className="row small">
        <span className="badge">{result.llm.provider ?? "no provider"} · {result.llm.model ?? "—"}</span>
        <span>{u.calls} calls</span>
        <span>{u.input_tokens.toLocaleString()} in / {u.output_tokens.toLocaleString()} out tokens</span>
        <span>{u.latency_ms.toLocaleString()} ms model latency</span>
        <span>est. cost {u.estimated_cost_usd === null ? "unknown" : money(u.estimated_cost_usd, "USD")}</span>
      </div>
      {result.llm.calls.length === 0 ? (
        <div className="empty">No LLM calls were made (provider not configured). The rule-based parser and template recommendation were used.</div>
      ) : (
        <div className="table-wrap">
          <table>
            <thead><tr><th>Purpose</th><th>Model</th><th>Prompt (name@version#hash)</th><th>Status</th><th className="num">Latency</th><th className="num">Tokens in/out</th><th className="num">Est. cost</th></tr></thead>
            <tbody>
              {result.llm.calls.map((c, i) => (
                <tr key={i}>
                  <td>{c.purpose}</td><td>{c.model}</td><td><code>{c.prompt}</code></td>
                  <td>{c.ok ? <span className="badge ok">ok</span> : <span className="badge err" title={c.error ?? ""}>error</span>}
                    {c.error && <div className="small muted">{c.error}</div>}</td>
                  <td className="num">{c.latency_ms} ms</td>
                  <td className="num">{c.input_tokens} / {c.output_tokens}</td>
                  <td className="num">{c.estimated_cost_usd === null ? "—" : `$${c.estimated_cost_usd.toFixed(5)}`}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
