import type { Availability, ProductRecord, SearchStatus } from "./types";

export function money(value: number | null | undefined, currency: string | null | undefined): string {
  if (value === null || value === undefined) return "—";
  try {
    return new Intl.NumberFormat("en-US", { style: "currency", currency: currency || "USD", maximumFractionDigits: 2 }).format(value);
  } catch {
    return `${value.toFixed(2)} ${currency ?? ""}`;
  }
}

export function productPrice(p: ProductRecord): string {
  if (p.price_converted !== null) return money(p.price_converted, p.target_currency);
  if (p.price !== null) return `${money(p.price, p.currency)} (not converted)`;
  return "Price unavailable";
}

export const availabilityLabel: Record<Availability, string> = {
  in_stock: "In stock",
  low_stock: "Low stock",
  out_of_stock: "Out of stock",
  unknown: "Unknown",
};

export const statusLabel: Record<SearchStatus, string> = {
  completed: "Completed",
  completed_with_warnings: "Completed with warnings",
  no_match: "No match",
  needs_clarification: "Needs clarification",
  failed: "Failed",
};

export function dateTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  return new Date(iso).toLocaleString("en-GB", { dateStyle: "medium", timeStyle: "short" });
}

export function shortDate(iso: string | null | undefined): string {
  if (!iso) return "—";
  return new Date(iso).toLocaleDateString("en-GB", { day: "2-digit", month: "short", year: "numeric" });
}

export function specLabel(key: string): string {
  const map: Record<string, string> = {
    ram_gb: "RAM (GB)", storage_gb: "Storage (GB)", screen_inches: "Screen (in)", refresh_hz: "Refresh (Hz)",
    battery_mah: "Battery (mAh)", battery_hours: "Battery (h)", camera_mp: "Camera (MP)", weight_kg: "Weight (kg)",
    cpu: "CPU", gpu: "GPU", os: "OS", resolution: "Resolution", noise_cancelling: "Noise cancelling", connectivity: "Connectivity",
  };
  return map[key] ?? key;
}

export function isArabic(text: string): boolean {
  return /[؀-ۿ]/.test(text);
}
