import { NextRequest, NextResponse } from "next/server";
import { resolveApexBackendBaseUrl } from "@/lib/api/backend-url";
import { requireJWT, getJWTFromRequest } from "@/lib/auth/jwt-middleware";

export const dynamic = "force-dynamic";

const API_BASE_URL = resolveApexBackendBaseUrl();
const DISABLED = { enabled: false, configured: false };

/**
 * Proxy to the backend GET /knowledge-base/status.
 * The backend only mounts that route while KNOWLEDGE_BASE_ENABLED is on, so a 404 (or any
 * failure) means "disabled" and the Knowledge Base item stays hidden.
 */
export async function GET(request: NextRequest) {
  const authResponse = await requireJWT(request);
  if (authResponse) {
    return authResponse;
  }
  const jwtToken = await getJWTFromRequest(request);
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  if (jwtToken) {
    headers.Authorization = `Bearer ${jwtToken}`;
  }

  try {
    const res = await fetch(`${API_BASE_URL}/knowledge-base/status`, {
      method: "GET",
      headers,
      cache: "no-store",
    });
    if (!res.ok) {
      return NextResponse.json(DISABLED, { status: 200 });
    }
    const data = await res.json().catch(() => DISABLED);
    return NextResponse.json(
      { enabled: data?.enabled === true, configured: data?.configured === true },
      { status: 200 }
    );
  } catch {
    return NextResponse.json(DISABLED, { status: 200 });
  }
}
