"use client";

import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import type { KbArticle } from "@/lib/types";

export default function KnowledgePage() {
  const [articles, setArticles] = useState<KbArticle[]>([]);
  const [q, setQ] = useState("");
  const [hits, setHits] = useState<Awaited<ReturnType<typeof api.kbSearch>> | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [kind, setKind] = useState("");

  useEffect(() => {
    api.kb().then((a) => {
      setArticles(a);
      const hash = window.location.hash.slice(1);
      if (hash) setTimeout(() => document.getElementById(hash)?.scrollIntoView({ behavior: "smooth", block: "start" }), 50);
    }).catch((e) => setError(e.message));
  }, []);

  async function search(e: React.FormEvent) {
    e.preventDefault();
    if (q.trim().length < 2) return;
    try {
      setHits(await api.kbSearch(q));
    } catch (err) {
      setError((err as Error).message);
    }
  }

  const kinds = Array.from(new Set(articles.map((a) => a.kind)));

  return (
    <div className="stack">
      <div className="card">
        <div className="card-head">
          <div>
            <h1>Knowledge base</h1>
            <p className="muted small">Synthetic FAQs, policies and product records for the fictional store. Drafts may only state facts from these articles and must cite them.</p>
          </div>
          <select value={kind} onChange={(e) => setKind(e.target.value)}>
            <option value="">All kinds ({articles.length})</option>
            {kinds.map((k) => <option key={k} value={k}>{k}</option>)}
          </select>
        </div>
        <form className="row" onSubmit={search}>
          <input dir="auto" style={{ flex: 1 }} placeholder="Try retrieval: e.g. كم مدة الضمان على الثرموستات؟ or do you ship to Hebron" value={q} onChange={(e) => setQ(e.target.value)} />
          <button className="primary">Search</button>
        </form>
        {hits && (
          <ol className="small">
            {hits.length === 0 && <li className="muted">No article matched. A message like this would be escalated (no_knowledge).</li>}
            {hits.map((h) => <li key={h.id}><a href={`#${h.id}`}>{h.id}</a> {h.title_en} · coverage {(h.coverage * 100).toFixed(0)}% · BM25 {h.score.toFixed(2)}</li>)}
          </ol>
        )}
        {error && <div className="banner err">{error}</div>}
      </div>
      {articles.filter((a) => !kind || a.kind === kind).map((a) => (
        <div key={a.id} id={a.id} className="card kb">
          <div className="card-head">
            <h2><code>{a.id}</code> {a.title_en}</h2>
            <span className="badge">{a.kind}</span>
          </div>
          <div className="grid-2">
            <p>{a.body_en}</p>
            <div dir="rtl"><strong>{a.title_ar}</strong><p>{a.body_ar}</p></div>
          </div>
          <div className="row tight">{a.tags.map((t) => <span key={t} className="badge">{t}</span>)}</div>
        </div>
      ))}
    </div>
  );
}
