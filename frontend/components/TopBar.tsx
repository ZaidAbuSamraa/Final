"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";

const LINKS = [
  { href: "/", label: "Search" },
  { href: "/history", label: "History" },
  { href: "/metrics", label: "AI usage" },
];

export function TopBar() {
  const pathname = usePathname();
  const [llm, setLlm] = useState<string>("");

  useEffect(() => {
    api.health()
      .then((h) => setLlm(h.llm.configured ? `LLM: ${h.llm.provider} · ${h.llm.model}` : "LLM not configured — rule-based fallback"))
      .catch(() => setLlm("Backend unreachable"));
  }, []);

  return (
    <header className="topbar">
      <div className="topbar-inner">
        <Link href="/" className="brand">Product Research Agent<small>GRIDS · Project 01</small></Link>
        <nav className="nav">
          {LINKS.map((l) => (
            <Link key={l.href} href={l.href}
              className={(l.href === "/" ? pathname === "/" || pathname.startsWith("/searches") : pathname.startsWith(l.href)) ? "active" : ""}>
              {l.label}
            </Link>
          ))}
        </nav>
        <span className="llm">{llm}</span>
      </div>
    </header>
  );
}
