import { NextRequest, NextResponse } from "next/server";
import { resolveApexBackendBaseUrl } from "@/lib/api/backend-url";
import { requireJWT, getJWTFromRequest } from "@/lib/auth/jwt-middleware";

export const dynamic = "force-dynamic";

const API_BASE_URL = resolveApexBackendBaseUrl();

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
    const res = await fetch(`${API_BASE_URL}/image-generation/status`, {
      method: "GET",
      headers,
      cache: "no-store",
    });
    const data = await res.json().catch(() => ({ success: false, configured: false }));
    return NextResponse.json(data, { status: res.status });
  } catch (error) {
    console.warn("[Image generation proxy] backend unreachable", error);
    return NextResponse.json({ success: false, configured: false }, { status: 502 });
  }
}