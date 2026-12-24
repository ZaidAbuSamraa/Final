"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { setReviewer, useReviewer } from "@/lib/reviewer";

const LINKS = [
  { href: "/", label: "Campaigns" },
  { href: "/new", label: "New campaign" },
  { href: "/brands", label: "Brands" },
  { href: "/metrics", label: "Metrics" },
];

export function TopBar() {
  const pathname = usePathname();
  const reviewer = useReviewer();
  const [status, setStatus] = useState("");

  useEffect(() => {
    api.meta()
      .then((m) => setStatus(m.models.configured ? "AI models ready · nothing is published automatically" : "No AI model configured (.env)"))
      .catch(() => setStatus("Backend unreachable"));
  }, []);

  const active = (href: string) => (href === "/" ? pathname === "/" || pathname.startsWith("/campaigns") : pathname.startsWith(href));
  return (
    <header className="topbar">
      <div className="topbar-inner">
        <Link href="/" className="brand">Marketing Engine<small>GRIDS · Project 03</small></Link>
        <nav className="nav">
          {LINKS.map((l) => <Link key={l.href} href={l.href} className={active(l.href) ? "active" : ""}>{l.label}</Link>)}
        </nav>
        <div className="topbar-right">
          <label className="reviewer" title="Recorded in the audit trail for every edit and approval">
            Your name
            <input value={reviewer} placeholder="required to act" maxLength={80} onChange={(e) => setReviewer(e.target.value)} />
          </label>
          <span className="llm">{status}</span>
        </div>
      </div>
    </header>
  );
}
