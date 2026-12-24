"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { ErrorBanner, Status } from "@/components/Badges";
import { api, assetUrl } from "@/lib/api";
import { LANGUAGE, message, PLATFORM, time } from "@/lib/format";
import type { Brand, CampaignSummary } from "@/lib/types";

const STATUSES = ["queued", "running", "in_review", "approved", "failed"];

export default function CampaignsPage() {
  const [items, setItems] = useState<CampaignSummary[] | null>(null);
  const [brands, setBrands] = useState<Brand[]>([]);
  const [q, setQ] = useState("");
  const [status, setStatus] = useState("");
  const [brand, setBrand] = useState("");
  const [error, setError] = useState("");

  const load = useCallback(() => {
    api.campaigns({ q, status, brand_id: brand })
      .then((r) => { setItems(r.items); setError(""); })
      .catch((e) => setError(message(e)));
  }, [q, status, brand]);

  useEffect(() => { api.brands().then(setBrands).catch(() => setBrands([])); }, []);
  useEffect(() => {
    const first = setTimeout(load, 200);
    const poll = setInterval(load, 5000);
    return () => { clearTimeout(first); clearInterval(poll); };
  }, [load]);

  return (
    <div className="stack">
      <div className="row"><h1>Campaigns</h1><Link href="/new" className="btn primary push">New campaign</Link></div>
      <ErrorBanner error={error} />
      <div className="filters">
        <input placeholder="Search title or product" value={q} maxLength={80} onChange={(e) => setQ(e.target.value)} aria-label="Search" />
        <select value={status} onChange={(e) => setStatus(e.target.value)} aria-label="Status"><option value="">Any status</option>{STATUSES.map((s) => <option key={s} value={s}>{s.replace("_", " ")}</option>)}</select>
        <select value={brand} onChange={(e) => setBrand(e.target.value)} aria-label="Brand"><option value="">Any brand</option>{brands.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}</select>
      </div>
      {items?.length === 0 && (
        <div className="card empty">
          {q || status || brand ? "No campaign matches these filters." : <>No campaigns yet. <Link href="/new">Create the first one</Link>; two sample briefs are ready to use.</>}
        </div>
      )}
      <div className="campaigns">{items?.map((c) => <CampaignCard key={c.id} c={c} />)}</div>
    </div>
  );
}

function CampaignCard({ c }: { c: CampaignSummary }) {
  const t = Math.max(1, c.items.total);
  const cover = c.cover_asset_id ? { backgroundImage: `url(${assetUrl(c.cover_asset_id)})` } : { background: `linear-gradient(135deg, ${c.brand.colors.primary}, ${c.brand.colors.accent})` };
  return (
    <Link href={`/campaigns/${c.id}`} className="campaign-card">
      <div className="cover" style={cover}><span>{c.brand.name}</span></div>
      <div className="inner">
        <div className="row tight"><b dir="auto">{c.title}</b><span className="push"><Status value={c.status} /></span></div>
        <div className="muted small">{LANGUAGE[c.language]} · {c.platforms.map((p) => PLATFORM[p]).join(", ")}</div>
        {c.items.total > 0 && (
          <>
            <div className="progress" aria-hidden><i style={{ width: `${(100 * c.items.approved) / t}%` }} /><i className="rejected" style={{ width: `${(100 * c.items.rejected) / t}%` }} /></div>
            <div className="small muted">{c.items.approved} of {c.items.total} approved{c.items.blocked > 0 && <span className="err-text"> · {c.items.blocked} need fixing</span>}</div>
          </>
        )}
        {c.error && <div className="small err-text">{c.error}</div>}
        <div className="small muted">{time(c.created_at)}</div>
      </div>
    </Link>
  );
}
