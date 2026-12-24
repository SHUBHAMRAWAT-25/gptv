import { NextRequest, NextResponse } from "next/server";
import { resolveApexBackendBaseUrl } from "@/lib/api/backend-url";
import { requireJWT, getJWTFromRequest } from "@/lib/auth/jwt-middleware";

export const dynamic = "force-dynamic";

const API_BASE_URL = resolveApexBackendBaseUrl();
// The reply holds a one-time sign-in link: never cache it.
const NO_STORE = { "Cache-Control": "no-store" };

// One-time Image Studio sign-in link (backend flag IMAGE_GEN_SSO_ENABLED).
export async function POST(request: NextRequest) {
  const authResponse = await requireJWT(request);
  if (authResponse) {
    return authResponse;
  }
  const jwtToken = await getJWTFromRequest(request);
  const headers: Record<string, string> = {};
  if (jwtToken) {
    headers.Authorization = `Bearer ${jwtToken}`;
  }

  try {
    const res = await fetch(`${API_BASE_URL}/image-generation/launch`, {
      method: "POST",
      headers,
      cache: "no-store",
    });
    const data = await res.json().catch(() => ({ success: false }));
    return NextResponse.json(data, { status: res.status, headers: NO_STORE });
  } catch {
    console.warn("[Image Studio launch proxy] backend unreachable");
    return NextResponse.json({ success: false }, { status: 502, headers: NO_STORE });
  }
}
