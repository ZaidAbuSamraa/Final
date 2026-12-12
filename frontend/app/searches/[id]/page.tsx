"use client";

import { use, useEffect, useState } from "react";
import Link from "next/link";
import { api } from "@/lib/api";
import type { SearchResult } from "@/lib/types";
import { ResultView } from "@/components/ResultView";

export default function SearchDetailPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const [result, setResult] = useState<SearchResult | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.getSearch(id).then(setResult).catch((e) => setError(e.message));
  }, [id]);

  if (error) return <div className="card"><div className="banner err">{error}</div><p><Link href="/">New search</Link></p></div>;
  if (!result) return <div className="card empty"><span className="spinner" /> Loading…</div>;
  return <ResultView result={result} />;
}
