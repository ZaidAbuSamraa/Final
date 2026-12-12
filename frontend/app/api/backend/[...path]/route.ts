// Server-side proxy to the FastAPI backend. It attaches the API key so the key never
// reaches the browser, and only forwards the backend's /api/* routes.
import { NextRequest } from "next/server";

const BACKEND_URL = process.env.BACKEND_URL ?? "http://localhost:8000";
const API_KEY = process.env.BACKEND_API_KEY ?? "";
const ALLOWED = /^(searches(\/[a-f0-9]{32}(\/export)?)?|meta|metrics|health|catalog\/[A-Z0-9-]{1,32})$/;

async function forward(req: NextRequest, path: string[], method: string) {
  const joined = path.join("/");
  if (!ALLOWED.test(joined)) {
    return Response.json({ detail: "not found" }, { status: 404 });
  }
  const url = `${BACKEND_URL}/api/${joined}${req.nextUrl.search}`;
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  if (API_KEY) headers["X-API-Key"] = API_KEY;
  try {
    const res = await fetch(url, {
      method,
      headers,
      body: method === "POST" ? await req.text() : undefined,
      cache: "no-store",
      signal: AbortSignal.timeout(120_000),
    });
    const out = new Headers();
    for (const h of ["content-type", "content-disposition", "x-request-id"]) {
      const v = res.headers.get(h);
      if (v) out.set(h, v);
    }
    return new Response(res.body, { status: res.status, headers: out });
  } catch {
    return Response.json({ detail: "backend unreachable - is the API running on " + BACKEND_URL + "?" }, { status: 502 });
  }
}

type Ctx = { params: Promise<{ path: string[] }> };

export async function GET(req: NextRequest, ctx: Ctx) {
  return forward(req, (await ctx.params).path, "GET");
}
export async function POST(req: NextRequest, ctx: Ctx) {
  return forward(req, (await ctx.params).path, "POST");
}
export async function DELETE(req: NextRequest, ctx: Ctx) {
  return forward(req, (await ctx.params).path, "DELETE");
}
