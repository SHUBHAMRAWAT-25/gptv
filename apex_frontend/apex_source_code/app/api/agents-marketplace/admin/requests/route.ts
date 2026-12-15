import { NextRequest, NextResponse } from "next/server";
import { getBackendProxyJwt } from "@/lib/server/backend-jwt";
import { assertFeatureAllowed } from "@/lib/server/require-feature";
import { resolveApexBackendBaseUrl } from "@/lib/backend-url";

export const dynamic = "force-dynamic";
export const revalidate = 0;

const BACKEND_URL = resolveApexBackendBaseUrl();

export async function GET(req: NextRequest) {
  try {
    console.log("[MARKETPLACE_ADMIN_REQUESTS_GET] Request received");
    
    const denied = await assertFeatureAllowed(req, "Marketplace");
    if (denied) return denied;

    const { searchParams } = new URL(req.url);
    // Support both camelCase (loginId) and snake_case (login_id) for compatibility
    const loginId = searchParams.get("loginId") || searchParams.get("login_id");
    const sessionId = searchParams.get("sessionId") || searchParams.get("session_id");

    console.log("[MARKETPLACE_ADMIN_REQUESTS_GET] Params:", { loginId, sessionId });

    if (!loginId || !sessionId) {
      console.error("[MARKETPLACE_ADMIN_REQUESTS_GET] Missing loginId or sessionId");
      return NextResponse.json(
        { message: "Missing loginId or sessionId" },
        { status: 400 }
      );
    }

    const jwtToken = await getBackendProxyJwt(req);
    const headers: HeadersInit = {};
    if (jwtToken) {
      headers["Authorization"] = `Bearer ${jwtToken}`;
    }

    const backendUrl = `${BACKEND_URL}/marketplace/admin/requests?login_id=${encodeURIComponent(loginId)}&session_id=${encodeURIComponent(sessionId)}`;
    console.log("[MARKETPLACE_ADMIN_REQUESTS_GET] Fetching from backend:", backendUrl);

    const backendRes = await fetch(backendUrl, {
      method: "GET",
      headers,
    });

    console.log("[MARKETPLACE_ADMIN_REQUESTS_GET] Backend response status:", backendRes.status, backendRes.statusText);

    if (!backendRes.ok) {
      const errorData = await backendRes.json().catch(() => ({}));
      console.error("[MARKETPLACE_ADMIN_REQUESTS_GET] Backend error response:", errorData);
      return NextResponse.json(
        { message: "We are currently experiencing heavy traffic. Please wait a moment and try again." },
        { status: backendRes.status }
      );
    }

    const data = await backendRes.json();
    console.log("[MARKETPLACE_ADMIN_REQUESTS_GET] Returning data:", data);
    return NextResponse.json(data);
  } catch (error) {
    console.error("[MARKETPLACE_ADMIN_REQUESTS_GET] Error:", error);
    return NextResponse.json(
      { message: "We are currently experiencing heavy traffic. Please wait a moment and try again." },
      { status: 500 }
    );
  }
}
