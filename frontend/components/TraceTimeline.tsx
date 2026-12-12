"use client";

import type { AgentStep } from "@/lib/types";

const KIND_LABEL: Record<string, string> = {
  security: "Security", intent: "Intent", plan: "Plan", replan: "Re-plan", tool: "Tool call", guard: "Guard",
  normalize: "Normalize", rank: "Rank", recommend: "Recommend",
};

export function TraceTimeline({ steps }: { steps: AgentStep[] }) {
  const total = steps.reduce((s, x) => s + x.duration_ms, 0);
  return (
    <div className="stack">
      <p className="small muted" style={{ margin: 0 }}>
        Every step the agent took, in order: the LLM plan, each validated tool call (with attempts, timeouts and errors),
        guard-rail interventions, normalization, ranking and the recommendation. Click a step to see its input and output.
      </p>
      <ol className="trace">
        {steps.map((s) => (
          <li key={s.step_no} className={s.status}>
            <details>
              <summary>
                <div className="row" style={{ gap: 8 }}>
                  <span className="small muted">#{s.step_no}</span>
                  <span className="badge">{KIND_LABEL[s.kind] ?? s.kind}</span>
                  <strong><code>{s.name}</code></strong>
                  <span className={`badge ${s.status === "ok" ? "ok" : s.status === "error" || s.status === "blocked" ? "err" : "warn"}`}>{s.status}</span>
                  <span className="small muted">{s.duration_ms} ms{s.attempts > 1 ? ` · ${s.attempts} attempts` : ""}</span>
                  {typeof s.output?.count === "number" && <span className="small muted">· {s.output.count as number} items</span>}
                </div>
                {s.error && <div className="small" style={{ color: "var(--err)", marginTop: 2 }}>{s.error}</div>}
              </summary>
              <div className="grid-2">
                <div><div className="small muted">input</div><pre>{JSON.stringify(s.input, null, 2)}</pre></div>
                <div><div className="small muted">output</div><pre>{JSON.stringify(s.output, null, 2)}</pre></div>
              </div>
            </details>
          </li>
        ))}
      </ol>
      <div className="small muted">Sum of step durations: {total} ms (searches run concurrently, so wall time can be lower).</div>
    </div>
  );
}
