"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { api, type IngestResult } from "@/lib/api";
import { CHANNEL_LABEL, label } from "@/lib/format";
import { notifyDataChanged } from "@/lib/reviewer";
import type { Channel, SampleMessage } from "@/lib/types";

const CHANNELS: Channel[] = ["web_form", "email", "whatsapp", "telegram"];

/**
 * Inject a message as if it arrived on a channel. Labelled samples make the demo repeatable; reusing an
 * event ID shows duplicate-webhook handling; "simulate failure" shows retries and the failed-step path.
 */
export function TestInbox({ failurePoints, onSent }: { failurePoints: string[]; onSent: () => void }) {
  const [samples, setSamples] = useState<SampleMessage[]>([]);
  const [sampleId, setSampleId] = useState("");
  const [channel, setChannel] = useState<Channel>("web_form");
  const [name, setName] = useState("Test Customer");
  const [contact, setContact] = useState("test.customer@example.test");
  const [subject, setSubject] = useState("");
  const [text, setText] = useState("");
  const [eventId, setEventId] = useState("");
  const [simulate, setSimulate] = useState("");
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<IngestResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [batch, setBatch] = useState<string | null>(null);

  useEffect(() => {
    api.samples().then(setSamples).catch(() => setSamples([]));
  }, []);

  function pick(id: string) {
    setSampleId(id);
    const s = samples.find((x) => x.id === id);
    if (!s) return;
    setChannel(s.channel);
    setName(s.sender.name ?? "");
    setContact(s.sender.email ?? s.sender.phone ?? s.sender.telegram_chat_id ?? "");
    setSubject(s.subject ?? "");
    setText(s.text);
    setEventId(`demo-${s.id}-${Date.now().toString(36)}`);
    setResult(null);
  }

  function sender(ch: Channel, n: string, c: string) {
    const out: Record<string, string> = {};
    if (n) out.name = n;
    if (ch === "telegram" && /^\d+$/.test(c)) out.telegram_chat_id = c;
    else if (c.includes("@")) out.email = c;
    else out.phone = c;
    return out;
  }

  async function submit() {
    setBusy(true);
    setError(null);
    try {
      const r = await api.testInbox({
        channel, sender: sender(channel, name, contact), subject: subject || null, text,
        event_id: eventId || null, simulate_failure: simulate || null,
      });
      setResult(r);
      notifyDataChanged();
      onSent();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function sendAll() {
    setBusy(true);
    setError(null);
    let done = 0;
    try {
      for (const s of samples) {
        setBatch(`Sending ${done + 1}/${samples.length}…`);
        await api.testInbox({ channel: s.channel, sender: s.sender, subject: s.subject ?? null, text: s.text, event_id: `batch-${s.id}` });
        done += 1;
      }
      setBatch(`Queued ${done} labelled samples. They are processed a few at a time (MAX_CONCURRENT_WORKFLOWS). Re-clicking re-sends the same event IDs, so they are ignored as duplicates.`);
      notifyDataChanged();
      onSent();
    } catch (e) {
      setError((e as Error).message);
      setBatch(null);
    } finally {
      setBusy(false);
    }
  }

  const sample = samples.find((s) => s.id === sampleId);

  return (
    <div className="card">
      <div className="card-head">
        <h2>Test inbox</h2>
        <span className="muted small">Synthetic messages only. They go through the same pipeline as webhooks.</span>
      </div>
      <div className="stack-sm">
        <select value={sampleId} onChange={(e) => pick(e.target.value)}>
          <option value="">Load a labelled sample…</option>
          {samples.map((s) => (
            <option key={s.id} value={s.id}>{s.id} · {label(s.label.category)} · {s.text.slice(0, 50)}</option>
          ))}
        </select>
        {sample && (
          <p className="small muted">Expected: {label(sample.label.category)} / {label(sample.label.intent)} / {sample.label.urgency} urgency → {label(sample.label.route)}</p>
        )}
        <div className="grid-2 tight">
          <select value={channel} onChange={(e) => setChannel(e.target.value as Channel)}>
            {CHANNELS.map((c) => <option key={c} value={c}>{CHANNEL_LABEL[c]}</option>)}
          </select>
          <input placeholder="Customer name" value={name} onChange={(e) => setName(e.target.value)} />
        </div>
        <input placeholder="Email, phone or Telegram chat ID" value={contact} onChange={(e) => setContact(e.target.value)} />
        {channel === "email" && <input placeholder="Subject" value={subject} onChange={(e) => setSubject(e.target.value)} />}
        <textarea dir="auto" placeholder="Customer message (Arabic or English)" value={text} onChange={(e) => setText(e.target.value)} maxLength={4000} />
        <div className="grid-2 tight">
          <input placeholder="Event ID (reuse one to test duplicates)" value={eventId} onChange={(e) => setEventId(e.target.value)} />
          <select value={simulate} onChange={(e) => setSimulate(e.target.value)} disabled={!failurePoints.length}>
            <option value="">No simulated failure</option>
            {failurePoints.map((f) => <option key={f} value={f}>Simulate {f} failure</option>)}
          </select>
        </div>
        <div className="row">
          <button className="primary" disabled={busy || !text.trim() || !contact.trim()} onClick={submit}>Send to inbox</button>
          <button disabled={busy || !samples.length} onClick={sendAll} title="Queue every labelled sample">Send all {samples.length} samples</button>
          {busy && <span className="spinner" />}
        </div>
        {result && (
          <div className={`banner ${result.duplicate ? "warn" : "ok"} small`}>
            {result.duplicate
              ? <>Duplicate delivery ignored (seen {result.duplicate_count + 1}×). No new message or workflow was created. </>
              : <>Accepted. The workflow is running. </>}
            <Link href={`/conversations/${result.conversation_id}`}>Open conversation →</Link>
          </div>
        )}
        {batch && <div className="banner ok small">{batch}</div>}
        {error && <div className="banner err small">{error}</div>}
      </div>
    </div>
  );
}
