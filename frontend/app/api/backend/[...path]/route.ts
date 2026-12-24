// Server-side proxy to the FastAPI backend. It attaches the API key so the key never reaches the browser, and only
// forwards an allow-list of the backend's /api/* routes.
import { NextRequest } from "next/server";

const BACKEND_URL = process.env.BACKEND_URL ?? "http://localhost:8002";
const API_KEY = process.env.BACKEND_API_KEY ?? "";
const MAX_BODY = 6_000_000;
const ID = "[a-f0-9]{16}";
const ALLOWED = new RegExp(
  "^(" +
    [
      "health", "meta", "metrics", "templates", "samples", "brands", "brands/[\\w-]{1,32}",
      "assets/reference", "assets/sample/[a-z-]+", `assets/${ID}/(file|review|retry)`,
      `campaigns(/${ID}(/(retry|approve|export|visuals|creatives))?)?`,
      `items/${ID}/(edit|regenerate|restore|approve|reject)`,
    ].join("|") +
    ")$",
);

async function forward(req: NextRequest, path: string[], method: string) {
  const joined = path.join("/");
  if (!ALLOWED.test(joined)) return Response.json({ detail: "not found" }, { status: 404 });
  // The proxy holds the key, so another website open in the same browser must not be able to use it.
  const site = req.headers.get("sec-fetch-site");
  if (method !== "GET" && site && site !== "same-origin") return Response.json({ detail: "cross-site request refused" }, { status: 403 });

  const headers: Record<string, string> = { "Content-Type": req.headers.get("content-type") ?? "application/json" };
  if (API_KEY) headers["X-API-Key"] = API_KEY;
  let body: ArrayBuffer | undefined;
  if (method !== "GET") {
    if (Number(req.headers.get("content-length") ?? 0) > MAX_BODY) return Response.json({ detail: "the file is too large" }, { status: 413 });
    body = await req.arrayBuffer();
    if (body.byteLength > MAX_BODY) return Response.json({ detail: "the file is too large" }, { status: 413 });
  }
  try {
    const res = await fetch(`${BACKEND_URL}/api/${joined}${req.nextUrl.search}`, {
      method, headers, body, cache: "no-store", signal: AbortSignal.timeout(150_000),
    });
    const out = new Headers();
    for (const h of ["content-type", "content-disposition", "cache-control", "x-content-type-options", "x-request-id"]) {
      const v = res.headers.get(h);
      if (v) out.set(h, v);
    }
    return new Response(res.body, { status: res.status, headers: out });
  } catch {
    return Response.json({ detail: `backend unreachable: is the API running on ${BACKEND_URL}?` }, { status: 502 });
  }
}

type Ctx = { params: Promise<{ path: string[] }> };

export async function GET(req: NextRequest, ctx: Ctx) {
  return forward(req, (await ctx.params).path, "GET");
}
export async function POST(req: NextRequest, ctx: Ctx) {
  return forward(req, (await ctx.params).path, "POST");
}
export async function PATCH(req: NextRequest, ctx: Ctx) {
  return forward(req, (await ctx.params).path, "PATCH");
}
