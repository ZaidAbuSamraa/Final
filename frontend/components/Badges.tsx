import { CATEGORY_TONE, CHANNEL_LABEL, STATE_LABEL, label, minutesLabel, priorityTone, stateTone } from "@/lib/format";
import type { Sla } from "@/lib/types";

export function StateBadge({ state }: { state: string | null | undefined }) {
  if (!state) return <span className="badge">—</span>;
  return <span className={`badge ${stateTone(state)}`}>{STATE_LABEL[state] ?? label(state)}</span>;
}

export function PriorityBadge({ priority }: { priority: string | null | undefined }) {
  if (!priority) return null;
  return <span className={`badge ${priorityTone(priority)}`}>{priority} priority</span>;
}

export function CategoryBadge({ category }: { category: string | null | undefined }) {
  if (!category) return <span className="badge">unclassified</span>;
  return <span className={`badge ${CATEGORY_TONE[category] ?? ""}`}>{label(category)}</span>;
}

export function ChannelBadge({ channel }: { channel: string }) {
  return <span className="badge channel">{CHANNEL_LABEL[channel] ?? channel}</span>;
}

export function SlaBadge({ sla }: { sla: Sla }) {
  if (!sla.due_at) return null;
  if (sla.responded_at) {
    return <span className={`badge ${sla.breached ? "err" : "ok"}`}>{sla.breached ? "SLA missed" : "SLA met"}</span>;
  }
  if (sla.minutes_left === null) return null;
  const tone = sla.breached ? "err" : sla.minutes_left < 30 ? "warn" : "";
  return <span className={`badge ${tone}`} title={`First reply due ${new Date(sla.due_at).toLocaleString("en-GB")}`}>SLA {minutesLabel(sla.minutes_left)}</span>;
}

export function ReasonList({ reasons }: { reasons: string[] }) {
  if (!reasons.length) return null;
  return (
    <span className="row tight">
      {reasons.map((r) => <span key={r} className="badge warn">{label(r)}</span>)}
    </span>
  );
}
