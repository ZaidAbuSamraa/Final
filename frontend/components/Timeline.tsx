import { STATE_LABEL, label } from "@/lib/format";
import type { WorkflowEvent } from "@/lib/types";

const STEP_LABEL: Record<string, string> = {
  receive: "Receive", classify: "Classify", retrieve: "Retrieve knowledge", crm: "Update CRM & assign", draft: "Draft & decide",
  approve: "Approved by a person", reject: "Rejected by a person", human_draft: "Reply written by a person",
  retry_requested: "Retry requested", send: "Send (after approval)",
};

export function Timeline({ events }: { events: WorkflowEvent[] }) {
  if (!events.length) return <p className="muted">No events yet.</p>;
  return (
    <ol className="trace">
      {events.map((e) => (
        <li key={e.id} className={e.status === "ok" ? "ok" : e.status === "retry" ? "warning" : e.status === "error" ? "error" : ""}>
          <details>
            <summary>
              <strong>{STEP_LABEL[e.step] ?? label(e.step)}</strong>{" "}
              <span className="muted small">
                {e.status}{e.attempt > 1 ? ` · attempt ${e.attempt}` : ""}
                {e.to_state ? ` → ${STATE_LABEL[e.to_state] ?? e.to_state}` : ""} · {e.duration_ms} ms ·{" "}
                {new Date(e.created_at).toLocaleTimeString("en-GB")}
              </span>
            </summary>
            {e.detail && <pre>{JSON.stringify(e.detail, null, 2)}</pre>}
          </details>
        </li>
      ))}
    </ol>
  );
}
