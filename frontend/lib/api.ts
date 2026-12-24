import type {
  Asset, Body, Brand, BrandInput, Brief, CampaignDetail, CampaignSummary, ChecklistKey, Item, Meta, Metrics, Sample, Template,
} from "./types";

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
      else if (Array.isArray(body.detail)) {
        detail = body.detail
          .map((d: { loc?: (string | number)[]; msg: string }) => `${(d.loc ?? []).filter((x) => x !== "body" && x !== "brief").join(" › ")}: ${d.msg}`)
          .join("; ");
      }
    } catch {
      /* non-JSON error body */
    }
    throw new ApiError(res.status, detail);
  }
  return res.json() as Promise<T>;
}

const send = (method: string, body: unknown): RequestInit => ({
  method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
});

export const assetUrl = (id: string) => `${BASE}/assets/${id}/file`;
export const exportUrl = (id: string, format: string, scope: string) => `${BASE}/campaigns/${id}/export?format=${format}&scope=${scope}`;

export const api = {
  meta: () => request<Meta>("meta"),
  metrics: () => request<Metrics>("metrics"),
  templates: () => request<Template[]>("templates"),
  samples: () => request<Sample[]>("samples"),
  brands: () => request<Brand[]>("brands"),
  createBrand: (b: BrandInput) => request<Brand>("brands", send("POST", b)),
  updateBrand: (id: string, b: BrandInput) => request<Brand>(`brands/${id}`, send("PATCH", b)),

  campaigns: (params: { status?: string; brand_id?: string; q?: string }) => {
    const qs = new URLSearchParams(Object.entries(params).filter((e): e is [string, string] => Boolean(e[1])));
    return request<{ total: number; items: CampaignSummary[] }>(`campaigns?${qs}`);
  },
  campaign: (id: string) => request<CampaignDetail>(`campaigns/${id}`),
  create: (brief: Brief, reviewer: string, reference_asset_ids: string[], simulate_failure: string | null) =>
    request<CampaignSummary>("campaigns", send("POST", { brief, reviewer, reference_asset_ids, simulate_failure })),
  retry: (id: string, reviewer: string) => request(`campaigns/${id}/retry`, send("POST", { reviewer })),
  approveCampaign: (id: string, reviewer: string) => request(`campaigns/${id}/approve`, send("POST", { reviewer })),

  edit: (id: string, reviewer: string, body: Body) => request<Item>(`items/${id}/edit`, send("POST", { reviewer, body })),
  regenerate: (id: string, reviewer: string, instruction: string) => request<Item>(`items/${id}/regenerate`, send("POST", { reviewer, instruction })),
  restore: (id: string, reviewer: string, version: number) => request<Item>(`items/${id}/restore`, send("POST", { reviewer, version })),
  approve: (id: string, reviewer: string, checklist: Record<ChecklistKey, boolean>, override_note: string) =>
    request<Item>(`items/${id}/approve`, send("POST", { reviewer, checklist, override_note })),
  reject: (id: string, reviewer: string, note: string) => request<Item>(`items/${id}/reject`, send("POST", { reviewer, note })),

  uploadReference: (file: File, reviewer: string, rights: string, note: string) => {
    const form = new FormData();
    form.set("file", file);
    form.set("rights", rights);
    form.set("rights_note", note);
    form.set("rights_confirmed", "true");
    form.set("reviewer", reviewer);
    return request<Asset>("assets/reference", { method: "POST", body: form });
  },
  useSampleImage: (name: string, reviewer: string) => request<Asset>(`assets/sample/${name}`, send("POST", { reviewer })),
  reviewAsset: (id: string, reviewer: string, decision: "approved" | "rejected") => request<Asset>(`assets/${id}/review`, send("POST", { reviewer, decision })),
  retryAsset: (id: string, reviewer: string) => request<Asset>(`assets/${id}/retry`, send("POST", { reviewer })),
  newVisual: (id: string, reviewer: string, platform: string, concept_index: number, prompt: string) =>
    request<Asset>(`campaigns/${id}/visuals`, send("POST", { reviewer, platform, concept_index, prompt })),
  newCreatives: (id: string, reviewer: string, language: string, platform: string, background_asset_id: string | null) =>
    request<Asset[]>(`campaigns/${id}/creatives`, send("POST", { reviewer, language, platform, background_asset_id })),
};
