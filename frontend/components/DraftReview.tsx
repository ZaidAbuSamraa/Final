"use client";

import { useState } from "react";
import { api } from "@/lib/api";
import { isArabic, label } from "@/lib/format";
import { notifyDataChanged, useReviewer } from "@/lib/reviewer";
import type { Draft, RunSummary } from "@/lib/types";

/**
 * Human-in-the-loop review of the current draft: approve as is, edit then approve, reject, or write a
 * reply from scratch. Nothing is sent to the customer without one of these approvals.
 */
export function DraftReview({ run, draft, onDone }: { run: RunSummary; draft: Draft | null; onDone: () => void }) {
  const reviewer = useReviewer();
  const [mode, setMode] = useState<"view" | "edit" | "reject" | "write">("view");
  const [body, setBody] = useState(draft?.body ?? "");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const canAct = run.state === "awaiting_approval" || run.state === "escalated";
  const needName = !reviewer.trim();

  async function act(fn: () => Promise<unknown>) {
    setBusy(true);
    setError(null);
    try {
      await fn();
      setMode("view");
      setNote("");
      notifyDataChanged();
      onDone();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="draft">
      {draft ? (
        <>
          <div className="row tight">
            <strong>Draft v{draft.version}</strong>
            <span className={`badge ${draft.generated_by === "llm" ? "accent" : draft.generated_by === "human" ? "ok" : ""}`}>
              {draft.generated_by === "llm" ? "AI draft" : draft.generated_by === "human" ? "written by a person" : "template"}
            </span>
            {draft.kind === "holding" && <span className="badge warn" title="Acknowledges the message without answering; a person must follow up">holding reply</span>}
            {draft.citations.map((c) => <a key={c} className="badge" href={`/knowledge#${c}`} target="_blank" rel="noreferrer">{c}</a>)}
            <span className="muted small">by {draft.created_by}</span>
          </div>
          {mode === "edit" || mode === "write" ? (
            <textarea dir="auto" rows={7} value={body} onChange={(e) => setBody(e.target.value)} maxLength={2000} />
          ) : (
            <pre className="draft-body" dir={isArabic(draft.body) ? "rtl" : "ltr"}>{draft.body}</pre>
          )}
          {draft.grounding_issues.length > 0 && (
            <div className="banner warn small">Grounding checks flagged:
              <ul>{draft.grounding_issues.map((i) => <li key={i}>{i}</li>)}</ul>
            </div>
          )}
        </>
      ) : (
        <p className="muted">No pending draft.</p>
      )}

      {canAct && (
        <div className="stack-sm">
          {mode === "reject" && (
            <input placeholder="Why is this draft rejected? (required)" value={note} onChange={(e) => setNote(e.target.value)} maxLength={500} />
          )}
          {mode === "write" && !draft && <textarea dir="auto" rows={6} value={body} onChange={(e) => setBody(e.target.value)} />}
          {(mode === "edit") && (
            <input placeholder="Note for the audit trail (optional)" value={note} onChange={(e) => setNote(e.target.value)} maxLength={500} />
          )}
          <div className="row">
            {mode === "view" && draft && (
              <>
                <button className="primary" disabled={busy || needName} onClick={() => act(() => api.approve(draft.id, reviewer))}>
                  Approve &amp; send
                </button>
                <button disabled={busy || needName} onClick={() => { setBody(draft.body); setMode("edit"); }}>Edit</button>
                <button disabled={busy || needName} onClick={() => setMode("reject")}>Reject</button>
              </>
            )}
            {mode === "view" && (
              <button disabled={busy || needName} onClick={() => { setBody(""); setMode("write"); }}>Write my own reply</button>
            )}
            {mode === "edit" && draft && (
              <button className="primary" disabled={busy || body.trim().length < 2} onClick={() => act(() => api.approve(draft.id, reviewer, body, note))}>
                Approve edited reply
              </button>
            )}
            {mode === "reject" && draft && (
              <button className="danger" disabled={busy || note.trim().length < 3} onClick={() => act(() => api.reject(draft.id, reviewer, note))}>
                Confirm reject
              </button>
            )}
            {mode === "write" && (
              <button className="primary" disabled={busy || body.trim().length < 2} onClick={() => act(() => api.humanDraft(run.id, reviewer, body))}>
                Save as draft
              </button>
            )}
            {mode !== "view" && <button disabled={busy} onClick={() => { setMode("view"); setError(null); }}>Cancel</button>}
            {busy && <span className="spinner" />}
          </div>
          {needName && <p className="small warn-text">Enter your reviewer name in the top bar to act on drafts.</p>}
          {run.state === "escalated" && run.reasons.length > 0 && (
            <p className="small muted">Escalated because: {run.reasons.map(label).join(", ")}.</p>
          )}
        </div>
      )}
      {error && <div className="banner err small">{error}</div>}
    </div>
  );
}
