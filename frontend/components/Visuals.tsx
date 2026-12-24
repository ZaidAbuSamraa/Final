"use client";

import { useState } from "react";
import { api, assetUrl } from "@/lib/api";
import { LANGUAGE, message, PLATFORM } from "@/lib/format";
import type { Asset, CampaignDetail, Meta } from "@/lib/types";
import { ErrorBanner, Status } from "./Badges";

export function Visuals({ campaign, meta, reviewer, editable, onChange }: {
  campaign: CampaignDetail; meta: Meta; reviewer: string; editable: boolean; onChange: () => void;
}) {
  const languages = campaign.brief.language === "both" ? ["ar", "en"] : [campaign.brief.language];
  const generated = campaign.assets.filter((a) => a.kind === "generated");
  const ready = generated.filter((a) => a.status === "ready");
  const concepts = campaign.analysis?.visual_concepts ?? [];
  const [platform, setPlatform] = useState(campaign.brief.platforms[0]);
  const [concept, setConcept] = useState(0);
  const [prompt, setPrompt] = useState("");
  const [language, setLanguage] = useState(languages[0]);
  const [background, setBackground] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const backgroundId = background ?? ready.at(-1)?.id ?? "";

  const run = async (action: () => Promise<unknown>) => {
    if (reviewer.trim().length < 2) return setError("Enter your name in the top bar first.");
    setBusy(true);
    setError("");
    try {
      await action();
      onChange();
    } catch (e) {
      setError(message(e));
    } finally {
      setBusy(false);
    }
  };
  const platforms = campaign.brief.platforms.map((p) => <option key={p} value={p}>{PLATFORM[p]} ({meta.platforms.find((x) => x.key === p)?.creative_size.join("×")})</option>);
  const section = (title: string, hint: string, assets: Asset[]) => assets.length > 0 && (
    <section className="card">
      <div className="card-head"><h2>{title}</h2><span className="muted small">{hint}</span></div>
      <div className="assets">{assets.map((a) => <AssetCard key={a.id} asset={a} busy={busy} editable={editable} run={run} reviewer={reviewer} />)}</div>
    </section>
  );

  return (
    <div className="stack">
      <ErrorBanner error={error} />
      {editable && (
        <div className="grid-2">
          <section className="card stack-sm">
            <h2>Generate an AI visual</h2>
            <label className="field"><span>Concept from the analysis</span>
              <select value={concept} onChange={(e) => setConcept(Number(e.target.value))} disabled={!!prompt}>{concepts.map((c, i) => <option key={i} value={i}>{c.title}</option>)}</select>
              {!prompt && <small>{concepts[concept]?.prompt}</small>}
            </label>
            <label className="field"><span>Or describe your own scene (English)</span><input value={prompt} maxLength={700} onChange={(e) => setPrompt(e.target.value)} /></label>
            <label className="field"><span>Format</span><select value={platform} onChange={(e) => setPlatform(e.target.value)}>{platforms}</select></label>
            <button className="primary" disabled={busy || !meta.models.image.configured} onClick={() => run(() => api.newVisual(campaign.id, reviewer, platform, concept, prompt))}>Generate visual</button>
            <p className="muted small">Model: {meta.models.image.model}. Only the scene description is sent, never the brand or the brief.</p>
          </section>
          <section className="card stack-sm">
            <h2>Compose ad variants (A/B/C)</h2>
            <p className="muted small">Combines your headlines and calls to action with the brand colours in three layouts. The text comes from the campaign, not from the image model.</p>
            <label className="field"><span>Language</span><select value={language} onChange={(e) => setLanguage(e.target.value as "ar" | "en")}>{languages.map((l) => <option key={l} value={l}>{LANGUAGE[l]}</option>)}</select></label>
            <label className="field"><span>Format</span><select value={platform} onChange={(e) => setPlatform(e.target.value)}>{platforms}</select></label>
            <label className="field"><span>Background</span>
              <select value={backgroundId} onChange={(e) => setBackground(e.target.value)}>
                {ready.map((a, i) => <option key={a.id} value={a.id}>AI visual {i + 1}: {String(a.details.concept)}</option>)}
                <option value="">Brand colours only (no AI image)</option>
              </select>
            </label>
            <button className="primary" disabled={busy} onClick={() => run(() => api.newCreatives(campaign.id, reviewer, language, platform, backgroundId || null))}>Compose 3 variants</button>
          </section>
        </div>
      )}
      {section("Ad creatives", "composed from campaign copy", campaign.assets.filter((a) => a.kind === "creative").reverse())}
      {section("AI-generated visuals", "illustrative scenes, not product photos", [...generated].reverse())}
      {section("Reference images", "input for the vision model; never exported", campaign.assets.filter((a) => a.kind === "reference"))}
      {campaign.assets.length === 0 && <div className="card empty">No images yet.</div>}
    </div>
  );
}

function AssetCard({ asset: a, busy, editable, run, reviewer }: {
  asset: Asset; busy: boolean; editable: boolean; run: (f: () => Promise<unknown>) => void; reviewer: string;
}) {
  const d = a.details as Record<string, string>;
  const label = a.kind === "creative" ? `Variant ${d.variant} · ${d.layout} · ${LANGUAGE[d.language]}` : a.kind === "generated" ? d.concept : "Reference image";
  return (
    <figure className="asset" style={{ margin: 0 }}>
      {/* eslint-disable-next-line @next/next/no-img-element */}
      {a.status === "ready" ? <a href={assetUrl(a.id)} target="_blank" rel="noreferrer"><img src={assetUrl(a.id)} alt={label} loading="lazy" /></a>
        : <div className="noimg">{a.status === "generating" ? <span className="spinner" /> : "The image model failed"}</div>}
      <figcaption className="inner">
        <b>{label}</b>
        <div className="row tight">
          {a.kind !== "reference" && <Status value={a.status === "ready" ? a.approval : a.status} />}
          {a.ai_generated && <span className="badge accent">AI-generated</span>}
          {a.kind === "reference" && <span className="badge">rights: {d.rights}</span>}
          {a.width && <span className="muted small">{a.width}×{a.height}</span>}
        </div>
        {a.error && <span className="err-text">{a.error}</span>}
        {a.attributes && (
          <div className="stack-sm small">
            <div>{a.attributes.summary}</div>
            <div className="muted">Colours: {a.attributes.colors.join(", ") || "–"} · Materials: {a.attributes.materials.join(", ") || "–"}</div>
            <div className="muted" dir="auto">Printed text: {a.attributes.visible_text.join(" / ") || "none"}</div>
          </div>
        )}
        {a.kind !== "reference" && (
          <details className="small"><summary className="muted">Metadata</summary>
            <pre>{JSON.stringify({ ...a.details, sha256: a.sha256, size_bytes: a.size_bytes, reviewed_by: a.reviewed_by }, null, 1)}</pre>
          </details>
        )}
        {editable && a.kind !== "reference" && (
          <div className="row tight">
            {a.status === "failed" && a.kind === "generated" && <button className="sm" disabled={busy} onClick={() => run(() => api.retryAsset(a.id, reviewer))}>Try again</button>}
            {a.status === "ready" && a.approval !== "approved" && <button className="sm primary" disabled={busy} onClick={() => run(() => api.reviewAsset(a.id, reviewer, "approved"))}>Approve</button>}
            {a.status === "ready" && a.approval !== "rejected" && <button className="sm" disabled={busy} onClick={() => run(() => api.reviewAsset(a.id, reviewer, "rejected"))}>Reject</button>}
          </div>
        )}
      </figcaption>
    </figure>
  );
}
