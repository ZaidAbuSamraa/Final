"use client";

import { useCallback, useEffect, useState } from "react";
import { ErrorBanner } from "@/components/Badges";
import { api } from "@/lib/api";
import { message } from "@/lib/format";
import type { Brand, BrandInput, Colors } from "@/lib/types";

const BLANK: BrandInput = {
  name: "", name_ar: "", description: "", voice: "", dos: [], donts: [], banned_terms: [], required_hashtags: [],
  colors: { primary: "#2f5bd3", accent: "#f2a541", background: "#ffffff", text: "#16191f" },
};
const LISTS = ["dos", "donts", "banned_terms", "required_hashtags"] as const;
const LABEL = { dos: "Do", donts: "Do not", banned_terms: "Banned terms", required_hashtags: "Required hashtags" };

export default function BrandsPage() {
  const [brands, setBrands] = useState<Brand[]>([]);
  const [editing, setEditing] = useState<{ id: string | null; form: BrandInput } | null>(null);
  const [error, setError] = useState("");
  const load = useCallback(() => { api.brands().then(setBrands).catch((e) => setError(message(e))); }, []);
  useEffect(load, [load]);

  const save = async () => {
    if (!editing) return;
    try {
      setError("");
      await (editing.id ? api.updateBrand(editing.id, editing.form) : api.createBrand(editing.form));
      setEditing(null);
      load();
    } catch (e) {
      setError(message(e));
    }
  };
  const edit = (b: Brand) => {
    const { id, is_synthetic: _, ...form } = b;
    setEditing({ id, form });
  };

  return (
    <div className="stack">
      <div className="row"><h1>Brands</h1><span className="muted">Rules every campaign of the brand is written with and checked against.</span>
        <button className="primary push" onClick={() => setEditing({ id: null, form: BLANK })}>New brand</button></div>
      <ErrorBanner error={error} />
      {editing && <BrandForm key={editing.id ?? "new"} form={editing.form} isNew={!editing.id} onChange={(form) => setEditing({ ...editing, form })} onSave={save} onCancel={() => setEditing(null)} />}
      <div className="grid-2">
        {brands.map((b) => (
          <section key={b.id} className="card stack-sm">
            <div className="row"><h2>{b.name} · {b.name_ar}</h2>{b.is_synthetic && <span className="badge">fictional</span>}<button className="sm push" onClick={() => edit(b)}>Edit</button></div>
            <div className="swatches">{Object.entries(b.colors).map(([k, v]) => <i key={k} style={{ background: v }} title={`${k}: ${v}`} />)}</div>
            <p>{b.description}</p>
            <p className="muted">{b.voice}</p>
            {LISTS.map((k) => b[k].length > 0 && <div key={k}><span className="label">{LABEL[k]}</span><ul className="plain-list">{b[k].map((x) => <li key={x}><bdi>{x}</bdi></li>)}</ul></div>)}
          </section>
        ))}
      </div>
    </div>
  );
}

function BrandForm({ form, isNew, onChange, onSave, onCancel }: { form: BrandInput; isNew: boolean; onChange: (f: BrandInput) => void; onSave: () => void; onCancel: () => void }) {
  return (
    <form className="card stack-sm" onSubmit={(e) => { e.preventDefault(); onSave(); }}>
      <h2>{isNew ? "New brand" : `Edit ${form.name}`}</h2>
      <div className="grid-2 tight">
        <label className="field"><span>Name</span><input required minLength={2} maxLength={80} value={form.name} onChange={(e) => onChange({ ...form, name: e.target.value })} /></label>
        <label className="field"><span>Name in Arabic</span><input required minLength={2} maxLength={80} dir="rtl" value={form.name_ar} onChange={(e) => onChange({ ...form, name_ar: e.target.value })} /></label>
        <label className="field"><span>Description</span><textarea maxLength={600} value={form.description} onChange={(e) => onChange({ ...form, description: e.target.value })} /></label>
        <label className="field"><span>Voice</span><textarea maxLength={600} value={form.voice} onChange={(e) => onChange({ ...form, voice: e.target.value })} /></label>
        {LISTS.map((k) => (
          <label key={k} className="field"><span>{LABEL[k]}, one per line</span>
            <textarea dir="auto" defaultValue={form[k].join("\n")} onChange={(e) => onChange({ ...form, [k]: e.target.value.split("\n").map((x) => x.trim()).filter(Boolean) })} /></label>
        ))}
      </div>
      <div className="row">{(Object.keys(form.colors) as (keyof Colors)[]).map((k) => (
        <label key={k} className="row tight small">{k}<input type="color" value={form.colors[k]} style={{ width: 48, padding: 2 }} onChange={(e) => onChange({ ...form, colors: { ...form.colors, [k]: e.target.value } })} /></label>
      ))}</div>
      <div className="row tight"><button type="submit" className="primary">Save brand</button><button type="button" onClick={onCancel}>Cancel</button></div>
    </form>
  );
}
