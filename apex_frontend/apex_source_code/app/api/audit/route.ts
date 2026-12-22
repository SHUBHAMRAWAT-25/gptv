import { NextRequest, NextResponse } from "next/server";
import { API_PATHS } from "@/lib/config/constants";
import { requireJWT, getJWTFromRequest } from "@/lib/auth/jwt-middleware";

export const dynamic = "force-dynamic";

/**
 * Forwards minimal audit events to the Python backend (rotating file log).
 * Body: { loginId, feature, surface?: "frontend" }
 */
export async function POST(request: NextRequest) {
  const jwtError = await requireJWT(request);
  if (jwtError) {
    return jwtError;
  }

  let body: { loginId?: string; feature?: string; surface?: string };
  try {
    body = await request.json();
  } catch {
    return NextResponse.json({ ok: false, error: "invalid json" }, { status: 400 });
  }

  const login_id = String(body.loginId || "").trim() || "anonymous";
  const feature = String(body.feature || "").trim();
  const surface = (body.surface || "frontend").toLowerCase();

  if (!feature) {
    return NextResponse.json({ ok: false, error: "feature required" }, { status: 400 });
  }

  const jwtToken = await getJWTFromRequest(request);
  const headers: HeadersInit = {
    "Content-Type": "application/json",
  };
  if (jwtToken) {
    headers["Authorization"] = `Bearer ${jwtToken}`;
  }

  try {
    const res = await fetch(API_PATHS.audit, {
      method: "POST",
      headers,
      body: JSON.stringify({
        login_id,
        feature: feature.slice(0, 64),
        surface: surface === "backend" ? "backend" : "frontend",
      }),
    });
    const data = await res.json().catch(() => ({}));
    return NextResponse.json(data, { status: res.ok ? 200 : res.status });
  } catch (e) {
    const msg = e instanceof Error ? e.message : "audit forward failed";
    return NextResponse.json({ ok: false, error: msg }, { status: 502 });
  }
}
