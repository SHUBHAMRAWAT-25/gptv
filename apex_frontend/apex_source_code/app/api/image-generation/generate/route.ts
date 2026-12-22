import { NextRequest, NextResponse } from "next/server";
import { resolveApexBackendBaseUrl } from "@/lib/api/backend-url";
import { requireJWT, getJWTFromRequest } from "@/lib/auth/jwt-middleware";

export const dynamic = "force-dynamic";

const API_BASE_URL = resolveApexBackendBaseUrl();

export async function POST(request: NextRequest) {
  const authResponse = await requireJWT(request);
  if (authResponse) {
    return authResponse;
  }
  const jwtToken = await getJWTFromRequest(request);
  let body: unknown;
  try {
    body = await request.json();
  } catch {
    return NextResponse.json({ success: false, error: "Invalid JSON body" }, { status: 400 });
  }

  const headers: Record<string, string> = { "Content-Type": "application/json" };
  if (jwtToken) {
    headers.Authorization = `Bearer ${jwtToken}`;
  }

  try {
    const res = await fetch(`${API_BASE_URL}/image-generation/generate`, {
      method: "POST",
      headers,
      body: JSON.stringify(body),
      cache: "no-store",
    });
    const data = await res.json().catch(() => ({ success: false, error: `Backend returned ${res.status}` }));
    return NextResponse.json(data, { status: res.status });
  } catch (error) {
    console.warn("[Image generation proxy] backend unreachable", error);
    return NextResponse.json({ success: false, error: "The server could not be reached." }, { status: 502 });
  }
}