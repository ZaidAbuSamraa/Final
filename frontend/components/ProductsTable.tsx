"use client";

import { Fragment, useMemo, useState } from "react";
import { availabilityLabel, money, shortDate, specLabel } from "@/lib/format";
import type { ProductRecord } from "@/lib/types";

type Sort = "rank" | "price" | "rating";

export function ProductsTable({ products, recommendedKey }: { products: ProductRecord[]; recommendedKey: string | null }) {
  const [source, setSource] = useState("all");
  const [inStockOnly, setInStockOnly] = useState(false);
  const [maxPrice, setMaxPrice] = useState("");
  const [sort, setSort] = useState<Sort>("rank");
  const [open, setOpen] = useState<string | null>(null);

  const sources = useMemo(() => Array.from(new Set(products.flatMap((p) => p.sources.map((s) => s.source)))), [products]);
  const rows = useMemo(() => {
    const limit = parseFloat(maxPrice);
    const list = products.filter((p) =>
      (source === "all" || p.sources.some((s) => s.source === source)) &&
      (!inStockOnly || p.availability === "in_stock" || p.availability === "low_stock") &&
      (isNaN(limit) || (p.price_converted !== null && p.price_converted <= limit)));
    const val = (p: ProductRecord) =>
      sort === "price" ? p.price_converted ?? Infinity : sort === "rating" ? -(p.rating ?? -1) : p.rank ?? Infinity;
    return [...list].sort((a, b) => val(a) - val(b));
  }, [products, source, inStockOnly, maxPrice, sort]);

  if (!products.length) return <div className="empty">No ranked products.</div>;
  const cur = products[0].target_currency;

  return (
    <div className="stack">
      <div className="row small">
        <label className="row">Source
          <select value={source} onChange={(e) => setSource(e.target.value)}>
            <option value="all">All</option>
            {sources.map((s) => <option key={s} value={s}>{s}</option>)}
          </select>
        </label>
        <label className="row"><input type="checkbox" checked={inStockOnly} onChange={(e) => setInStockOnly(e.target.checked)} /> Available only</label>
        <label className="row">Max price ({cur})
          <input type="number" min={0} value={maxPrice} onChange={(e) => setMaxPrice(e.target.value)} style={{ width: 100 }} />
        </label>
        <label className="row">Sort
          <select value={sort} onChange={(e) => setSort(e.target.value as Sort)}>
            <option value="rank">Rank</option><option value="price">Price</option><option value="rating">Rating</option>
          </select>
        </label>
        <span className="muted">{rows.length} of {products.length} shown</span>
      </div>
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th className="num">#</th><th>Product</th><th className="num">Price ({cur})</th><th>Availability</th>
              <th className="num">Rating</th><th>Requested specs</th><th>Score</th><th>Sources</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((p) => (
              <Fragment key={p.product_key}>
                <tr className={p.product_key === recommendedKey ? "recommended" : ""}>
                  <td className="num">{p.rank}</td>
                  <td dir="auto">
                    <strong>{p.name}</strong>
                    <div className="small muted">{p.brand ?? "—"} · <code>{p.product_key}</code></div>
                    <div className="row" style={{ gap: 4, marginTop: 4 }}>
                      {p.product_key === recommendedKey && <span className="badge accent">recommended</span>}
                      {p.is_stale && <span className="badge warn" title={`last updated ${shortDate(p.data_updated_at)}`}>stale data</span>}
                      {p.missing_fields.map((m) => <span key={m} className="badge warn">missing {m.replace("_", " ")}</span>)}
                      {p.conflicts.map((c) => <span key={c.field} className="badge err" title={c.resolution}>{c.field} conflict</span>)}
                    </div>
                  </td>
                  <td className="num">
                    {p.price_converted !== null ? money(p.price_converted, p.target_currency) : <span className="badge warn">unavailable</span>}
                    {p.price !== null && p.currency !== p.target_currency && (
                      <div className="small muted" title={`${p.fx_source ?? ""} rate ${p.fx_rate ?? ""}`}>{money(p.price, p.currency)}</div>
                    )}
                  </td>
                  <td><span className={`badge ${p.availability === "in_stock" ? "ok" : p.availability === "out_of_stock" ? "err" : "warn"}`}>{availabilityLabel[p.availability]}</span>
                    {p.stock !== null && <div className="small muted">stock {p.stock}</div>}</td>
                  <td className="num">{p.rating ?? "—"}</td>
                  <td className="small">
                    {p.spec_checks.length === 0 ? <span className="muted">none requested</span> : p.spec_checks.map((c) => (
                      <div key={c.spec}>
                        <span className={`badge ${c.status === "met" ? "ok" : c.status === "unknown" ? "warn" : "err"}`}>{c.status}</span>{" "}
                        {specLabel(c.spec)}: {c.actual === null || c.actual === undefined ? "?" : String(c.actual)}
                      </div>
                    ))}
                  </td>
                  <td style={{ minWidth: 110 }}>
                    <div className="row" style={{ gap: 6 }}>
                      <div className="score-bar" style={{ flex: 1 }}><span style={{ width: `${(p.score ?? 0) * 100}%` }} /></div>
                      <span className="small">{p.score?.toFixed(3)}</span>
                    </div>
                    <button className="small" style={{ padding: "2px 6px", marginTop: 4 }} onClick={() => setOpen(open === p.product_key ? null : p.product_key)}>
                      {open === p.product_key ? "hide" : "why?"}
                    </button>
                  </td>
                  <td className="small">
                    {p.sources.map((s) => (
                      <div key={s.url}><a href={s.url} target="_blank" rel="noreferrer">{s.source} ↗</a>
                        <div className="muted">retrieved {shortDate(s.retrieved_at)}</div></div>
                    ))}
                  </td>
                </tr>
                {open === p.product_key && (
                  <tr>
                    <td />
                    <td colSpan={7}>
                      <div className="grid-2">
                        <div>
                          <h3>Score breakdown</h3>
                          <table className="small" style={{ marginTop: 6 }}>
                            <tbody>
                              {Object.entries(p.score_breakdown).map(([k, v]) => (
                                <tr key={k}><td>{k.replace("_", " ")}</td><td className="num">{v.toFixed(2)}</td></tr>
                              ))}
                            </tbody>
                          </table>
                        </div>
                        <div>
                          <h3>All specs</h3>
                          <dl className="kv small" style={{ marginTop: 6 }}>
                            {Object.keys(p.specs).length === 0 && <dd className="muted">No specs provided by the source.</dd>}
                            {Object.entries(p.specs).map(([k, v]) => <Fragment key={k}><dt>{specLabel(k)}</dt><dd>{String(v)}</dd></Fragment>)}
                          </dl>
                          {p.conflicts.map((c) => (
                            <div key={c.field} className="banner err small" style={{ marginTop: 8 }}>
                              <strong>{c.field} conflict:</strong>{" "}
                              {c.values.map((v) => `${v.source}: ${v.value}${v.stale ? " (stale)" : ""}`).join(" vs ")} — {c.resolution}
                            </div>
                          ))}
                          <div className="small muted" style={{ marginTop: 8 }}>
                            Data updated {shortDate(p.data_updated_at)}{p.fx_source && ` · FX: ${p.fx_source}`}
                          </div>
                        </div>
                      </div>
                    </td>
                  </tr>
                )}
              </Fragment>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
