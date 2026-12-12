"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { api } from "@/lib/api";
import type { Meta } from "@/lib/types";

const EXAMPLES = [
  "gaming laptop under $1000 with 16GB RAM",
  "بدي جوال سامسونج بحدود ٥٠٠ دولار",
  "سماعات عزل ضوضاء تحت 300 شيكل",
  "tablet between 300 and 500 USD, in stock",
  "شاشة العاب 27 انش تحت 1500 شيكل",
  "I need a phone under 500",
  "laptop under $100 with 64GB RAM",
  "something nice for my mom",
];

const FAILURES = [
  { key: "external_api", label: "External product API" },
  { key: "fx_api", label: "Exchange-rate API" },
  { key: "llm", label: "LLM" },
];

export default function SearchPage() {
  const router = useRouter();
  const [query, setQuery] = useState("");
  const [currency, setCurrency] = useState("");
  const [includeExternal, setIncludeExternal] = useState(true);
  const [failures, setFailures] = useState<string[]>([]);
  const [meta, setMeta] = useState<Meta | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.meta().then(setMeta).catch((e) => setError(`Could not load configuration: ${e.message}`));
  }, []);

  async function submit(e?: React.FormEvent) {
    e?.preventDefault();
    if (query.trim().length < 2 || busy) return;
    setBusy(true);
    setError(null);
    try {
      const result = await api.createSearch({
        query: query.trim(),
        target_currency: currency || null,
        simulate_failures: failures,
        include_external: includeExternal,
      });
      router.push(`/searches/${result.id}`);
    } catch (err) {
      setError((err as Error).message);
      setBusy(false);
    }
  }

  return (
    <div className="stack">
      <section className="card">
        <div className="card-head">
          <div>
            <h1>Find, compare and choose a product</h1>
            <p className="muted" style={{ margin: "4px 0 0" }}>
              Describe what you need in Arabic or English: category, budget and currency, and any specs.
            </p>
          </div>
        </div>
        <form onSubmit={submit} className="stack">
          <textarea
            dir="auto"
            value={query}
            maxLength={500}
            placeholder="e.g. gaming laptop under $1000 with 16GB RAM — أو: بدي لابتوب للدراسة تحت 3000 شيكل"
            onChange={(e) => setQuery(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) submit();
            }}
          />
          <div className="row">
            {EXAMPLES.map((ex) => (
              <button type="button" key={ex} className="chip" dir="auto" onClick={() => setQuery(ex)}>{ex}</button>
            ))}
          </div>
          <div className="row" style={{ justifyContent: "space-between" }}>
            <div className="row">
              <label className="row small">
                Show prices in
                <select value={currency} onChange={(e) => setCurrency(e.target.value)}>
                  <option value="">Budget currency (auto)</option>
                  {meta?.currencies.map((c) => <option key={c} value={c}>{c}</option>)}
                </select>
              </label>
              <label className="row small">
                <input type="checkbox" checked={includeExternal} onChange={(e) => setIncludeExternal(e.target.checked)} />
                Include live external API
              </label>
            </div>
            <button className="primary" type="submit" disabled={busy || query.trim().length < 2}>
              {busy ? <><span className="spinner" /> Agent working…</> : "Search & recommend"}
            </button>
          </div>
          {meta?.fault_injection_enabled && (
            <details>
              <summary className="small muted" style={{ cursor: "pointer" }}>Demo: simulate failures</summary>
              <div className="row small" style={{ marginTop: 8 }}>
                {FAILURES.map((f) => (
                  <label key={f.key} className="row">
                    <input type="checkbox" checked={failures.includes(f.key)}
                      onChange={(e) => setFailures((prev) => e.target.checked ? [...prev, f.key] : prev.filter((x) => x !== f.key))} />
                    {f.label} unavailable
                  </label>
                ))}
              </div>
            </details>
          )}
          {error && <div className="banner err">{error}</div>}
        </form>
      </section>

      {meta && (
        <section className="grid-3">
          <div className="card">
            <h2>Agent tools</h2>
            <ul className="small" style={{ paddingLeft: 18, marginBottom: 0 }}>
              {meta.tools.map((t) => <li key={t.name}><code>{t.name}</code> — {t.description}</li>)}
            </ul>
          </div>
          <div className="card">
            <h2>Ranking criteria</h2>
            <table className="small" style={{ marginTop: 8 }}>
              <tbody>
                {Object.entries(meta.ranking.weights).map(([k, w]) => (
                  <tr key={k} title={meta.ranking.criteria[k]}>
                    <td>{k.replace("_", " ")}</td>
                    <td className="num">{Math.round(w * 100)}%</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="card">
            <h2>Guard rails</h2>
            <dl className="kv" style={{ marginTop: 8 }}>
              <dt>Max agent steps</dt><dd>{meta.limits.agent_max_steps}</dd>
              <dt>Max re-plans</dt><dd>{meta.limits.agent_max_replans}</dd>
              <dt>Tool timeout</dt><dd>{meta.limits.tool_timeout_s}s</dd>
              <dt>Tool retries</dt><dd>{meta.limits.tool_max_retries}</dd>
              <dt>Stale after</dt><dd>{meta.stale_after_days} days</dd>
              <dt>Prompts</dt><dd>{meta.prompts.map((p) => `${p.name}@${p.version}`).join(", ")}</dd>
            </dl>
          </div>
        </section>
      )}
    </div>
  );
}
