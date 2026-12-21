"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { api } from "@/lib/api";
import { DATA_EVENT, setReviewer, useReviewer } from "@/lib/reviewer";
import type { Counters } from "@/lib/types";

const LINKS: { href: string; label: string; badge?: keyof Counters; tone?: string }[] = [
  { href: "/", label: "Inbox" },
  { href: "/approvals", label: "Approvals", badge: "approvals", tone: "accent" },
  { href: "/leads", label: "Leads", badge: "reminders_due", tone: "warn" },
  { href: "/workflows", label: "Workflows", badge: "failed", tone: "err" },
  { href: "/metrics", label: "Metrics" },
  { href: "/knowledge", label: "Knowledge" },
];

export function TopBar() {
  const pathname = usePathname();
  const reviewer = useReviewer();
  const [counters, setCounters] = useState<Counters | null>(null);
  const [status, setStatus] = useState("");

  const refresh = useCallback(() => {
    api.counters().then(setCounters).catch(() => setCounters(null));
  }, []);

  useEffect(() => {
    api.meta()
      .then((m) => setStatus(`${m.llm.configured ? `LLM: ${m.llm.model}` : "LLM off: rule fallback"} · outbound: ${m.outbound_mode}`))
      .catch(() => setStatus("Backend unreachable"));
    refresh();
    const t = setInterval(refresh, 10_000);
    window.addEventListener(DATA_EVENT, refresh);
    return () => {
      clearInterval(t);
      window.removeEventListener(DATA_EVENT, refresh);
    };
  }, [refresh]);

  const active = (href: string) =>
    href === "/" ? pathname === "/" || pathname.startsWith("/conversations") : pathname.startsWith(href);

  return (
    <header className="topbar">
      <div className="topbar-inner">
        <Link href="/" className="brand">Support Automation<small>GRIDS · Project 02</small></Link>
        <nav className="nav">
          {LINKS.map((l) => {
            const n = l.badge && counters ? counters[l.badge] : 0;
            return (
              <Link key={l.href} href={l.href} className={active(l.href) ? "active" : ""}>
                {l.label}
                {n > 0 && <span className={`count ${l.tone ?? ""}`}>{n}</span>}
              </Link>
            );
          })}
        </nav>
        <div className="topbar-right">
          <label className="reviewer" title="Recorded in the audit trail for every approval, edit and retry">
            Reviewer
            <input value={reviewer} placeholder="your name" maxLength={80} onChange={(e) => setReviewer(e.target.value)} />
          </label>
          <span className="llm">{status}</span>
        </div>
      </div>
    </header>
  );
}
