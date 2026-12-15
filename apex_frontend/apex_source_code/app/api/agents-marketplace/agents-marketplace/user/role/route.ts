import { NextRequest, NextResponse } from "next/server";
import { getBackendProxyJwt } from "@/lib/server/backend-jwt";
import { assertFeatureAllowed } from "@/lib/server/require-feature";
import { resolveApexBackendBaseUrl } from "@/lib/backend-url";

export const dynamic = "force-dynamic";
export const revalidate = 0;

const BACKEND_URL = resolveApexBackendBaseUrl();

export async function GET(req: NextRequest) {
  try {
    const denied = await assertFeatureAllowed(req, "Marketplace");
    if (denied) return denied;

    const { searchParams } = new URL(req.url);
    const loginId = searchParams.get("login_id") || searchParams.get("loginId");
    const sessionId = searchParams.get("session_id") || searchParams.get("sessionId");

    if (!loginId) {
      return NextResponse.json(
        { role: "user", is_admin: false, is_superadmin: false },
        { status: 200 }
      );
    }

    const jwtToken = await getBackendProxyJwt(req);
    const headers: HeadersInit = {};
    if (jwtToken) {
      headers["Authorization"] = `Bearer ${jwtToken}`;
    }

    const params = new URLSearchParams({ login_id: loginId });
    if (sessionId) params.set("session_id", sessionId);

    const backendRes = await fetch(
      `${BACKEND_URL}/marketplace/user/role?${params.toString()}`,
      { method: "GET", headers }
    );

    if (!backendRes.ok) {
      // Fail-open: treat as normal user if backend is unavailable
      return NextResponse.json(
        { role: "user", is_admin: false, is_superadmin: false },
        { status: 200 }
      );
    }

    const data = await backendRes.json();
    return NextResponse.json(data);
  } catch (error) {
    console.error("[MARKETPLACE_USER_ROLE_GET]", error);
    // Fail-open: treat as normal user on error
    return NextResponse.json(
      { role: "user", is_admin: false, is_superadmin: false },
      { status: 200 }
    );
  }
}
