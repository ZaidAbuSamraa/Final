import { seconds, time, usd, words } from "@/lib/format";
import type { CampaignDetail } from "@/lib/types";
import { Status } from "./Badges";

export function Activity({ campaign: c }: { campaign: CampaignDetail }) {
  const u = c.usage;
  return (
    <div className="stack">
      <section className="card">
        <div className="card-head"><h2>Pipeline log</h2></div>
        <div className="table-wrap"><table>
          <thead><tr><th>Time</th><th>Stage</th><th>Status</th><th>What happened</th><th className="num">Duration</th></tr></thead>
          <tbody>{c.events.filter((e) => e.status !== "started").map((e) => (
            <tr key={e.id}><td className="nowrap">{time(e.created_at)}</td><td>{e.stage}</td><td><Status value={e.status} /></td><td dir="auto">{e.message}</td><td className="num">{seconds(e.duration_ms)}</td></tr>
          ))}</tbody>
        </table></div>
      </section>
      <section className="card">
        <div className="card-head"><h2>Model calls</h2>
          <span className="muted small">{u.calls} calls · {u.input_tokens.toLocaleString()} in / {u.output_tokens.toLocaleString()} out tokens · about {usd(u.estimated_cost_usd)} at list price{u.cost_complete ? "" : " (some prices unknown)"}</span>
        </div>
        <div className="table-wrap"><table>
          <thead><tr><th>Purpose</th><th>Model</th><th>Prompt</th><th>Result</th><th className="num">Latency</th><th className="num">Tokens in/out</th><th className="num">Est. cost</th></tr></thead>
          <tbody>{c.model_calls.map((m) => (
            <tr key={m.id}><td>{words(m.purpose)}</td><td>{m.model}</td><td><code>{m.prompt}</code></td>
              <td>{m.ok ? <span className="badge ok">ok</span> : <span className="err-text">{m.error}</span>}</td>
              <td className="num">{seconds(m.latency_ms)}</td><td className="num">{m.input_tokens}/{m.output_tokens}</td>
              <td className="num">{m.estimated_cost_usd === null ? "unknown" : usd(m.estimated_cost_usd)}</td></tr>
          ))}</tbody>
        </table></div>
      </section>
      <section className="card">
        <div className="card-head"><h2>Audit trail</h2></div>
        <div className="table-wrap"><table>
          <thead><tr><th>Time</th><th>Who</th><th>Action</th><th>Details</th></tr></thead>
          <tbody>{c.audit.map((a) => (
            <tr key={a.id}><td className="nowrap">{time(a.created_at)}</td><td>{a.actor}</td><td>{words(a.action)}</td>
              <td className="small" dir="auto">{Object.entries(a.details).map(([k, v]) => `${words(k)}: ${typeof v === "object" ? JSON.stringify(v) : v}`).join(" · ")}</td></tr>
          ))}</tbody>
        </table></div>
      </section>
    </div>
  );
}
