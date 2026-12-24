import type { Issue } from "@/lib/types";
import { words } from "@/lib/format";

const TONE: Record<string, string> = {
  approved: "ok", ready: "ok", completed: "ok", in_review: "accent", running: "accent", queued: "accent", generating: "accent",
  failed: "err", rejected: "err", warning: "warn", skipped: "", pending: "",
};
export function Status({ value }: { value: string }) {
  return <span className={`badge ${TONE[value] ?? ""}`}>{words(value)}</span>;
}

export function Issues({ issues }: { issues: Issue[] }) {
  if (!issues.length) return null;
  const sorted = [...issues].sort((a, b) => Number(b.severity === "block") - Number(a.severity === "block"));
  return (
    <ul className="issues">
      {sorted.map((i, n) => (
        <li key={n} className={i.severity}>
          <b>{i.severity === "block" ? "Must fix" : "Check"} · {words(i.checklist)}</b> <span className="muted small">({i.source === "ai" ? "AI review" : "rule"})</span>
          <div dir="auto">{i.message}</div>
          {i.quote && <q dir="auto">{i.quote}</q>}
        </li>
      ))}
    </ul>
  );
}

export function Scores({ scores }: { scores: Record<string, number> | null }) {
  if (!scores) return <span className="badge warn">not scored by the AI reviewer</span>;
  return (
    <span className="scores">
      {Object.entries(scores).map(([k, v]) => <span key={k} className={`badge ${v >= 4 ? "ok" : v >= 3 ? "warn" : "err"}`}>{words(k)} {v}/5</span>)}
    </span>
  );
}

export function ErrorBanner({ error }: { error: string }) {
  return error ? <div className="banner err" role="alert">{error}</div> : null;
}
