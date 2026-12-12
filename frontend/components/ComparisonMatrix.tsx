"use client";

import { availabilityLabel, productPrice, specLabel } from "@/lib/format";
import type { ProductRecord } from "@/lib/types";

export function ComparisonMatrix({ products, highlights }: { products: ProductRecord[]; highlights: Record<string, string> }) {
  if (products.length === 0) return <div className="empty">Nothing to compare.</div>;
  const specKeys = Array.from(new Set(products.flatMap((p) => Object.keys(p.specs))));
  const isBest = (field: string, key: string) => highlights[field] === key;

  const rows: { label: string; field?: string; cell: (p: ProductRecord) => React.ReactNode }[] = [
    { label: "Rank / score", cell: (p) => `#${p.rank} · ${p.score?.toFixed(3)}` },
    { label: "Price", field: "cheapest", cell: (p) => productPrice(p) },
    { label: "Availability", cell: (p) => availabilityLabel[p.availability] },
    { label: "Rating", field: "highest_rated", cell: (p) => p.rating ?? "—" },
    ...specKeys.map((k) => ({
      label: specLabel(k), field: `best_${k}`,
      cell: (p: ProductRecord) => (p.specs[k] === undefined ? <span className="muted">unknown</span> : String(p.specs[k])),
    })),
    { label: "Sources", cell: (p) => p.sources.map((s) => <div key={s.url}><a href={s.url} target="_blank" rel="noreferrer">{s.source} ↗</a></div>) },
    { label: "Data flags", cell: (p) => [p.is_stale ? "stale" : null, ...p.missing_fields.map((m) => `missing ${m}`), ...p.conflicts.map((c) => `${c.field} conflict`)].filter(Boolean).join(", ") || "—" },
  ];

  return (
    <div className="stack">
      <p className="small muted" style={{ margin: 0 }}>Top {products.length} ranked products side by side. Bold cells are the best value in that row. "unknown" means the source did not provide the value; nothing is guessed.</p>
      <div className="table-wrap">
        <table>
          <thead>
            <tr><th />{products.map((p) => <th key={p.product_key} dir="auto" style={{ whiteSpace: "normal", minWidth: 150 }}>{p.name}</th>)}</tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.label}>
                <th style={{ position: "static" }}>{r.label}</th>
                {products.map((p) => (
                  <td key={p.product_key} style={r.field && isBest(r.field, p.product_key) ? { fontWeight: 700, color: "var(--ok)" } : undefined}>
                    {r.cell(p)}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
