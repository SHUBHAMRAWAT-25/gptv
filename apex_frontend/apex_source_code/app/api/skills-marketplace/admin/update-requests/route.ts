import { NextRequest, NextResponse } from "next/server";
import { assertFeatureAllowed } from "@/lib/server/require-feature";
import { resolveApexBackendBaseUrl } from "@/lib/api/backend-url";
import { backendAuthHeaders, forwardJson } from "@/lib/api/proxy";

export const dynamic = "force-dynamic";
export const revalidate = 0;

const BACKEND_URL = resolveApexBackendBaseUrl();

/**
 * GET /api/skills-marketplace/admin/update-requests
 * Admin views pending skill update requests
 */
export async function GET(req: NextRequest) {
  try {
    const denied = await assertFeatureAllowed(req, "Marketplace");
    if (denied) return denied;

    const { searchParams } = new URL(req.url);
    // Support both camelCase (loginId) and snake_case (login_id) for compatibility
    const loginId = searchParams.get("loginId") || searchParams.get("login_id");
    const sessionId = searchParams.get("sessionId") || searchParams.get("session_id");
    const status = searchParams.get("status") || "pending"; // 'pending', 'approved', 'rejected'

    if (!loginId) {
      return NextResponse.json(
        { message: "Missing loginId" },
        { status: 400 }
      );
    }

    const headers = await backendAuthHeaders(req);

    return await forwardJson(
      `${BACKEND_URL}/marketplace/admin/update-requests?login_id=${encodeURIComponent(loginId)}${sessionId ? `&session_id=${encodeURIComponent(sessionId)}` : ''}&status=${encodeURIComponent(status)}`,
      {
        method: "GET",
        headers,
      }, "SKILLS_ADMIN_UPDATE_REQUESTS_GET");
  } catch (error) {
    console.error("[SKILLS_ADMIN_UPDATE_REQUESTS_GET]", error);
    return NextResponse.json(
      { message: "We are currently experiencing heavy traffic. Please wait a moment and try again." },
      { status: 500 }
    );
  }
}