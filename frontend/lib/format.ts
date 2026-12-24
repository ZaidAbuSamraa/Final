export const PLATFORM: Record<string, string> = { instagram: "Instagram", facebook: "Facebook", x: "X", linkedin: "LinkedIn", tiktok: "TikTok" };
export const LANGUAGE: Record<string, string> = { ar: "Arabic", en: "English", both: "Arabic + English" };
export const KIND: Record<string, string> = { headlines: "Headlines", description: "Description", ctas: "Calls to action", caption: "Caption", plan_day: "Day" };

export const words = (s: string) => s.replace(/_/g, " ");
export const time = (iso: string | null) =>
  iso ? new Date(iso).toLocaleString("en-GB", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" }) : "";
export const seconds = (ms: number | null) => (ms === null ? "" : `${(ms / 1000).toFixed(1)} s`);
export const usd = (n: number) => (n === 0 ? "$0" : `$${n.toFixed(4)}`);
export const percent = (n: number | null) => (n === null ? "–" : `${Math.round(n * 100)}%`);
export const dir = (lang: string): "rtl" | "ltr" => (lang === "ar" ? "rtl" : "ltr");
export const message = (e: unknown) => (e instanceof Error ? e.message : "Something went wrong");
