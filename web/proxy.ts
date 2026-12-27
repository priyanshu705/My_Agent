import { NextResponse, type NextRequest } from "next/server";

/**
 * The backend sees every visitor coming from this website's own address, so limits per address would lock out everybody at once.
 * This passes the visitor's real address on, with a secret that proves it comes from here (PROXY_SECRET, the same in both projects).
 * Whatever a visitor sends in these two headers is always replaced.
 */
export function proxy(req: NextRequest) {
  const headers = new Headers(req.headers);
  const ip = req.headers.get("x-real-ip") || req.headers.get("x-forwarded-for")?.split(",")[0].trim() || "";
  headers.set("x-visitor-ip", ip);
  headers.set("x-proxy-secret", process.env.PROXY_SECRET || "");
  return NextResponse.next({ request: { headers } });
}

export const config = { matcher: "/api/:path*" };
