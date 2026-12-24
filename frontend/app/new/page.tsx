"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { ErrorBanner } from "@/components/Badges";
import { api, assetUrl } from "@/lib/api";
import { message, PLATFORM } from "@/lib/format";
import { useReviewer } from "@/lib/reviewer";
import type { Asset, Brand, Brief, Meta, Sample, Template } from "@/lib/types";

const BLANK: Brief = {
  title: "", brand_id: "", product_name: "", product_name_ar: "", product_type: "product", description: "", facts: [], offer: "",
  audience: "", objectives: ["awareness"], tone: "warm", language: "both", platforms: ["instagram"], constraints: [], must_include: [], link: null,
};
type ListField = "facts" | "constraints" | "must_include";
const lines = (s: string) => s.split("\n").map((x) => x.trim()).filter(Boolean);

export default function NewCampaign() {
  const router = useRouter();
  const reviewer = useReviewer();
  const [meta, setMeta] = useState<Meta | null>(null);
  const [brands, setBrands] = useState<Brand[]>([]);
  const [templates, setTemplates] = useState<Template[]>([]);
  const [samples, setSamples] = useState<Sample[]>([]);
  const [brief, setBrief] = useState<Brief>(BLANK);
  const [lists, setLists] = useState<Record<ListField, string>>({ facts: "", constraints: "", must_include: "" });
  const [template, setTemplate] = useState<Template | null>(null);
  const [images, setImages] = useState<Asset[]>([]);
  const [rights, setRights] = useState("own");
  const [confirmed, setConfirmed] = useState(false);
  const [simulate, setSimulate] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    Promise.all([api.meta(), api.brands(), api.templates(), api.samples()])
      .then(([m, b, t, s]) => {
        setMeta(m); setBrands(b); setTemplates(t); setSamples(s);
        setBrief((x) => ({ ...x, brand_id: x.brand_id || (b[0]?.id ?? "") }));
      })
      .catch((e) => setError(message(e)));
  }, []);

  const set = <K extends keyof Brief>(key: K, value: Brief[K]) => setBrief((b) => ({ ...b, [key]: value }));
  const toggle = (key: "platforms" | "objectives", value: string) =>
    set(key, brief[key].includes(value) ? brief[key].filter((x) => x !== value) : [...brief[key], value]);
  const guard = async (f: () => Promise<void>) => {
    if (reviewer.trim().length < 2) return setError("Enter your name in the top bar first. It is recorded with the campaign.");
    setBusy(true);
    setError("");
    try { await f(); } catch (e) { setError(message(e)); } finally { setBusy(false); }
  };

  const loadSample = (s: Sample) => guard(async () => {
    setBrief(s.brief);
    setLists({ facts: s.brief.facts.join("\n"), constraints: s.brief.constraints.join("\n"), must_include: s.brief.must_include.join("\n") });
    setTemplate(null);
    setImages([await api.useSampleImage(s.sample_image, reviewer)]);
  });
  const applyTemplate = (t: Template) => {
    setTemplate(t);
    setBrief((b) => ({ ...b, ...t.defaults }));
    if (t.defaults.constraints) setLists((l) => ({ ...l, constraints: t.defaults.constraints!.join("\n") }));
  };
  const upload = (file: File | undefined) => file && guard(async () => {
    const asset = await api.uploadReference(file, reviewer, rights, "");
    setImages((x) => [...x, asset]);
    setConfirmed(false);
  });
  const submit = () => guard(async () => {
    const full: Brief = { ...brief, facts: lines(lists.facts), constraints: lines(lists.constraints), must_include: lines(lists.must_include), link: brief.link || null };
    const c = await api.create(full, reviewer, images.map((i) => i.id), simulate || null);
    router.push(`/campaigns/${c.id}`);
  });

  if (!meta) return error ? <ErrorBanner error={error} /> : <div className="empty"><span className="spinner" /></div>;
  const list = (key: ListField, label: string, hint: string, rows: number) => (
    <label className="field"><span>{label}</span>
      <textarea dir="auto" rows={rows} value={lists[key]} onChange={(e) => setLists({ ...lists, [key]: e.target.value })} /><small>{hint}</small>
    </label>
  );

  return (
    <form className="stack" onSubmit={(e) => { e.preventDefault(); submit(); }}>
      <div className="row"><h1>New campaign</h1>
        <span className="push row tight"><span className="muted small">Fill with a sample:</span>
          {samples.map((s) => <button type="button" key={s.key} className="sm" disabled={busy} onClick={() => loadSample(s)}>{s.name}</button>)}</span>
      </div>
      <div className="row tight"><span className="muted small">Start from a template:</span>
        {templates.map((t) => <button type="button" key={t.key} title={t.description} className={`chip ${template?.key === t.key ? "active" : ""}`} onClick={() => applyTemplate(t)}>{t.name} · {t.name_ar}</button>)}</div>
      {template && <div className="banner warn">{template.description} Make sure the facts answer: {template.ask_for.join(" · ")}</div>}

      <div className="layout-side">
        <div className="stack">
          <section className="card stack-sm">
            <h2>What are we promoting?</h2>
            <div className="grid-2 tight">
              <label className="field"><span>Campaign title</span><input required minLength={3} maxLength={160} dir="auto" value={brief.title} onChange={(e) => set("title", e.target.value)} /></label>
              <label className="field"><span>Brand</span><select value={brief.brand_id} onChange={(e) => set("brand_id", e.target.value)}>{brands.map((b) => <option key={b.id} value={b.id}>{b.name} · {b.name_ar}</option>)}</select></label>
              <label className="field"><span>Product or service name</span><input required minLength={2} maxLength={120} value={brief.product_name} onChange={(e) => set("product_name", e.target.value)} /></label>
              <label className="field"><span>Name in Arabic (optional)</span><input dir="rtl" maxLength={120} value={brief.product_name_ar} onChange={(e) => set("product_name_ar", e.target.value)} /></label>
              <label className="field"><span>Type</span><select value={brief.product_type} onChange={(e) => set("product_type", e.target.value as Brief["product_type"])}><option value="product">Product</option><option value="service">Service</option></select></label>
              <label className="field"><span>Link (optional)</span><input type="url" value={brief.link ?? ""} onChange={(e) => set("link", e.target.value || null)} /></label>
            </div>
            <label className="field"><span>Description</span><textarea required minLength={20} maxLength={1200} dir="auto" rows={3} value={brief.description} onChange={(e) => set("description", e.target.value)} /></label>
            {list("facts", "Facts, one per line (2 to 12)", "The only source of claims, numbers and prices. Anything that is not here is flagged in the review.", 6)}
            <label className="field"><span>Offer (optional)</span><input dir="auto" maxLength={240} value={brief.offer} onChange={(e) => set("offer", e.target.value)} /></label>
          </section>
          <section className="card stack-sm">
            <h2>Rules</h2>
            <div className="grid-2 tight">
              {list("constraints", "Constraints, one per line", "For example: no health claims.", 3)}
              {list("must_include", "Required phrases, one per line", "Checked word for word in the captions of the same language.", 3)}
            </div>
          </section>
        </div>
        <div className="stack">
          <section className="card stack-sm">
            <h2>Audience and style</h2>
            <label className="field"><span>Audience</span><textarea required minLength={5} maxLength={400} dir="auto" rows={2} value={brief.audience} onChange={(e) => set("audience", e.target.value)} /></label>
            <div className="field"><span>Objectives (up to 3)</span><div className="checks">{meta.objectives.map((o) => <label key={o}><input type="checkbox" checked={brief.objectives.includes(o)} onChange={() => toggle("objectives", o)} />{o}</label>)}</div></div>
            <div className="field"><span>Platforms (up to 3)</span><div className="checks">{meta.platforms.map((p) => <label key={p.key} title={p.guidance}><input type="checkbox" checked={brief.platforms.includes(p.key)} onChange={() => toggle("platforms", p.key)} />{PLATFORM[p.key]}</label>)}</div></div>
            <div className="grid-2 tight">
              <label className="field"><span>Tone</span><select value={brief.tone} onChange={(e) => set("tone", e.target.value)}>{meta.tones.map((t) => <option key={t}>{t}</option>)}</select></label>
              <label className="field"><span>Language</span><select value={brief.language} onChange={(e) => set("language", e.target.value as Brief["language"])}><option value="both">Arabic + English</option><option value="ar">Arabic</option><option value="en">English</option></select></label>
            </div>
          </section>
          <section className="card stack-sm">
            <h2>Reference images (optional)</h2>
            {images.length > 0 && <div className="row tight">{images.map((i) => (
              <span key={i.id} style={{ display: "grid", gap: 4 }}>
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img src={assetUrl(i.id)} alt="reference" height={90} style={{ borderRadius: 8 }} />
                <button type="button" className="sm" onClick={() => setImages(images.filter((x) => x.id !== i.id))}>Remove</button>
              </span>
            ))}</div>}
            {images.length < meta.limits.reference_images && (
              <>
                <label className="field"><span>My right to use it</span><select value={rights} onChange={(e) => setRights(e.target.value)}><option value="own">We own the image</option><option value="licensed">We have a licence</option><option value="synthetic">It is synthetic or a mock-up</option></select></label>
                <label className="row tight" style={{ flexWrap: "nowrap", alignItems: "flex-start" }}><input type="checkbox" checked={confirmed} onChange={(e) => setConfirmed(e.target.checked)} /><span className="small">I may use this image, and it may be sent to the AI provider ({meta.models.vision}).</span></label>
                <input type="file" aria-label="Reference image" accept="image/jpeg,image/png,image/webp" disabled={!confirmed || busy} onChange={(e) => { upload(e.target.files?.[0]); e.target.value = ""; }} />
                <p className="muted small">JPEG, PNG or WebP up to {meta.limits.upload_mb} MB. Location and camera data are removed.</p>
              </>
            )}
          </section>
          {meta.fault_injection && (
            <label className="field card"><span>Demo: simulate a failed model call</span>
              <select value={simulate} onChange={(e) => setSimulate(e.target.value)}><option value="">Off</option>{meta.stages.filter((s) => s !== "revision").map((s) => <option key={s} value={s}>in “{s}”</option>)}</select>
            </label>
          )}
          <ErrorBanner error={error} />
          <button type="submit" className="primary" disabled={busy || !brief.platforms.length || !brief.objectives.length}>{busy ? <span className="spinner" /> : "Generate campaign"}</button>
          <p className="muted small">Takes about three to eight minutes on the free tier, mostly waiting for its per-minute limits. You review everything before it can be exported as approved.</p>
        </div>
      </div>
    </form>
  );
}
