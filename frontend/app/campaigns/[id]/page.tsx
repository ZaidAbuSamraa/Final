"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { Activity } from "@/components/Activity";
import { ErrorBanner, Status } from "@/components/Badges";
import { ItemCard } from "@/components/ItemCard";
import { Visuals } from "@/components/Visuals";
import { api, exportUrl } from "@/lib/api";
import { LANGUAGE, message, PLATFORM, seconds, words } from "@/lib/format";
import { useReviewer } from "@/lib/reviewer";
import type { CampaignDetail, Meta } from "@/lib/types";

type Tab = "content" | "plan" | "visuals" | "strategy" | "activity";

export default function CampaignPage() {
  const { id } = useParams<{ id: string }>();
  const reviewer = useReviewer();
  const [c, setCampaign] = useState<CampaignDetail | null>(null);
  const [meta, setMeta] = useState<Meta | null>(null);
  const [tab, setTab] = useState<Tab>("content");
  const [lang, setLang] = useState("all");
  const [error, setError] = useState("");
  const [actionError, setActionError] = useState("");

  const load = useCallback(() => api.campaign(id).then((d) => { setCampaign(d); setError(""); }).catch((e) => setError(message(e))), [id]);
  useEffect(() => { api.meta().then(setMeta).catch((e) => setError(message(e))); load(); }, [load]);

  const working = c ? ["queued", "running"].includes(c.status) || c.assets.some((a) => a.status === "generating") : false;
  useEffect(() => {
    if (!working) return;
    const t = setInterval(load, 2000);
    return () => clearInterval(t);
  }, [working, load]);

  if (!c || !meta) return error ? <ErrorBanner error={error} /> : <div className="empty"><span className="spinner" /></div>;

  const editable = c.status === "in_review" || c.status === "approved";
  const image = c.assets.filter((a) => a.kind === "generated" && a.status === "ready").at(-1)?.id ?? null;
  const act = async (f: () => Promise<unknown>) => {
    if (reviewer.trim().length < 2) return setActionError("Enter your name in the top bar first.");
    try {
      setActionError("");
      await f();
      await load();
    } catch (e) {
      setActionError(message(e));
    }
  };
  const copy = c.items_detail.filter((i) => i.kind !== "plan_day" && (lang === "all" || i.language === lang));
  const plan = c.items_detail.filter((i) => i.kind === "plan_day");
  const card = (i: (typeof copy)[number]) => (
    <ItemCard key={`${i.id}-${i.current_version}`} item={i} brand={c.brand} meta={meta} reviewer={reviewer} editable={editable} image={image} onChange={load} />
  );
  const tabs: [Tab, string][] = [["content", "Content"], ["plan", "7-day plan"], ["visuals", `Visuals (${c.assets.length})`], ["strategy", "Brief & strategy"], ["activity", "Activity & AI usage"]];

  return (
    <div className="stack">
      <div className="row">
        <div>
          <div className="small muted"><Link href="/">Campaigns</Link> / {c.brand.name}</div>
          <h1 dir="auto">{c.title}</h1>
          <div className="muted small">{c.product_name} · {LANGUAGE[c.language]} · {c.platforms.map((p) => PLATFORM[p]).join(", ")}</div>
        </div>
        <span className="push row tight">
          <Status value={c.status} />
          {c.status === "in_review" && <button className="primary" disabled={c.items.pending > 0} title={c.items.pending ? `${c.items.pending} items still need a decision` : ""} onClick={() => act(() => api.approveCampaign(c.id, reviewer))}>Approve campaign</button>}
          {editable && <ExportMenu id={c.id} approved={c.items.approved} />}
        </span>
      </div>
      <ErrorBanner error={error || actionError} />
      {c.status === "failed" && (
        <div className="banner err row"><span><b>The pipeline stopped.</b> {c.error}. Finished stages are kept; no text was made up.</span>
          <button className="push" onClick={() => act(() => api.retry(c.id, reviewer))}>Retry from “{c.stage}”</button></div>
      )}
      {c.status === "approved" && <div className="banner ok">Approved by {c.approved_by}. Export the files and publish them yourself; this system never posts anywhere.</div>}
      {c.status === "in_review" && <div className="small muted">{c.items.approved} of {c.items.total} items approved, {c.items.rejected} rejected, {c.items.pending} waiting{c.items.blocked > 0 && <b className="err-text"> ({c.items.blocked} with blocking issues)</b>}.</div>}
      <Stages campaign={c} meta={meta} />

      <div className="tabs" role="tablist">{tabs.map(([k, label]) => <button key={k} role="tab" aria-selected={tab === k} className={tab === k ? "active" : ""} onClick={() => setTab(k)}>{label}</button>)}</div>
      {tab === "content" && (
        <>
          {c.brief.language === "both" && (
            <div className="row tight">{[["all", "Both languages"], ["ar", "Arabic"], ["en", "English"]].map(([k, l]) => <button key={k} className={`sm ${lang === k ? "primary" : ""}`} onClick={() => setLang(k)}>{l}</button>)}</div>
          )}
          {copy.length ? <div className="item-grid">{copy.map(card)}</div> : <div className="card empty">{working ? "The copy appears here as soon as it is written." : "No copy yet."}</div>}
        </>
      )}
      {tab === "plan" && (plan.length ? <div className="item-grid">{plan.map(card)}</div> : <div className="card empty">The plan is not ready yet.</div>)}
      {tab === "visuals" && <Visuals campaign={c} meta={meta} reviewer={reviewer} editable={editable} onChange={load} />}
      {tab === "strategy" && <Strategy c={c} />}
      {tab === "activity" && <Activity campaign={c} />}
    </div>
  );
}

function Stages({ campaign: c, meta }: { campaign: CampaignDetail; meta: Meta }) {
  return (
    <ol className="stages">
      {meta.stages.map((name) => {
        const last = c.events.filter((e) => e.stage === name && !["warning", "started"].includes(e.status)).at(-1);
        const current = c.stage === name && c.status === "running";
        const state = current ? "running" : last?.status === "completed" ? "done" : (last?.status ?? "");
        return (
          <li key={name} className={state} title={last?.message}>
            <b>{name}</b>{current ? <span className="spinner" /> : <span className="muted">{last ? (last.status === "completed" ? seconds(last.duration_ms) : last.status) : "waiting"}</span>}
          </li>
        );
      })}
    </ol>
  );
}

function ExportMenu({ id, approved }: { id: string; approved: number }) {
  const [format, setFormat] = useState("zip");
  const [scope, setScope] = useState("approved");
  const ready = scope === "all" || approved > 0;
  return (
    <span className="row tight">
      <select aria-label="What to export" value={scope} onChange={(e) => setScope(e.target.value)}><option value="approved">Approved only</option><option value="all">Draft (everything)</option></select>
      <select aria-label="Export format" value={format} onChange={(e) => setFormat(e.target.value)}><option value="zip">ZIP with images</option><option value="json">JSON</option><option value="md">Text (Markdown)</option><option value="csv">Plan (CSV)</option></select>
      {ready ? <a className="btn" href={exportUrl(id, format, scope)} download>Export</a> : <button disabled title="Approve items first">Export</button>}
    </span>
  );
}

function List({ title, items }: { title: string; items: string[] }) {
  return items.length ? <div><span className="label">{title}</span><ul className="plain-list">{items.map((x, i) => <li key={i}><bdi>{x}</bdi></li>)}</ul></div> : null;
}

function Strategy({ c }: { c: CampaignDetail }) {
  const b = c.brief;
  const a = c.analysis;
  const facts = [...b.facts.map((f, i) => `[F${i + 1}] ${f}`), ...(b.offer ? [`[OFFER] ${b.offer}`] : [])];
  return (
    <div className="grid-2">
      <section className="card stack-sm">
        <h2>Brief</h2>
        <p dir="auto">{b.description}</p>
        <List title="Facts: the only source of claims" items={facts} />
        <dl className="kv"><dt>Audience</dt><dd>{b.audience}</dd><dt>Objectives</dt><dd>{b.objectives.join(", ")}</dd><dt>Tone</dt><dd>{b.tone}</dd>{b.link && <><dt>Link</dt><dd>{b.link}</dd></>}</dl>
        <List title="Constraints" items={b.constraints} />
        <List title="Must include" items={b.must_include} />
        <List title="Banned by the brand" items={c.brand.banned_terms} />
      </section>
      <section className="card stack-sm">
        <h2>AI analysis</h2>
        {!a ? <p className="muted">Not ready yet.</p> : (
          <>
            <p>{a.audience_insight}</p>
            <List title="Key messages" items={a.key_messages} />
            <List title="Creative angles" items={a.angles} />
            <List title="Risks to avoid" items={a.risks} />
            <List title="Missing from the brief" items={a.missing_info} />
            <List title="Tone of voice" items={[a.tone_guide_en, a.tone_guide_ar]} />
            <List title="Visual concepts" items={a.visual_concepts.map((v) => `${v.title}: ${v.prompt}`)} />
          </>
        )}
        <p className="muted small">{words(c.stage) === "done" ? "All stages finished." : `Next stage: ${c.stage}`}</p>
      </section>
    </div>
  );
}
