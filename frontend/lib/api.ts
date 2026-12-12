import type { HistoryItem, Meta, SearchResult } from "./types";

const BASE = "/api/backend";

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${BASE}/${path}`, { cache: "no-store", ...init });
  if (!res.ok) {
    let detail = `${res.status} ${res.statusText}`;
    try {
      const body = await res.json();
      if (typeof body.detail === "string") detail = body.detail;
      else if (Array.isArray(body.detail)) detail = body.detail.map((d: { msg: string }) => d.msg).join("; ");
    } catch {
      /* non-JSON error body */
    }
    throw new ApiError(res.status, detail);
  }
  if (res.status === 204) return undefined as T;
  return res.json() as Promise<T>;
}

export const api = {
  meta: () => request<Meta>("meta"),
  health: () => request<{ status: string; llm: { provider: string; model: string; configured: boolean } }>("health"),
  createSearch: (body: { query: string; target_currency?: string | null; simulate_failures?: string[]; include_external?: boolean }) =>
    request<SearchResult>("searches", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }),
  getSearch: (id: string) => request<SearchResult>(`searches/${id}`),
  deleteSearch: (id: string) => request<void>(`searches/${id}`, { method: "DELETE" }),
  listSearches: (params: Record<string, string>) => {
    const qs = new URLSearchParams(Object.entries(params).filter(([, v]) => v !== "")).toString();
    return request<{ total: number; items: HistoryItem[] }>(`searches${qs ? `?${qs}` : ""}`);
  },
  metrics: () => request<Record<string, unknown>>("metrics"),
  exportUrl: (id: string, format: "json" | "csv") => `${BASE}/searches/${id}/export?format=${format}`,
};
