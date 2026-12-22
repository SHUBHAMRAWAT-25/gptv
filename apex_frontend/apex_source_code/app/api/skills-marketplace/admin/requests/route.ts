import { NextRequest, NextResponse } from "next/server";
import { assertFeatureAllowed } from "@/lib/server/require-feature";
import { resolveApexBackendBaseUrl } from "@/lib/api/backend-url";
import { backendAuthHeaders, forwardJson } from "@/lib/api/proxy";

export const dynamic = "force-dynamic";
export const revalidate = 0;

const BACKEND_URL = resolveApexBackendBaseUrl();

export async function GET(req: NextRequest) {
  try {
    const denied = await assertFeatureAllowed(req, "Marketplace");
    if (denied) return denied;

    // Get query parameters
    const searchParams = req.nextUrl.searchParams;
    const loginId = searchParams.get("loginId");
    const sessionId = searchParams.get("sessionId");
    const page = searchParams.get("page") || "1";
    const page_size = searchParams.get("page_size") || "10";
    const sort_field = searchParams.get("sort_field") || "submitted_at";
    const sort_direction = searchParams.get("sort_direction") || "asc";

    if (!loginId || !sessionId) {
      return NextResponse.json(
        { detail: "Missing loginId or sessionId" },
        { status: 400 }
      );
    }

    const headers = await backendAuthHeaders(req);

    return await forwardJson(
      `${BACKEND_URL}/marketplace/skills/admin/requests?login_id=${encodeURIComponent(loginId)}&session_id=${encodeURIComponent(sessionId)}&page=${encodeURIComponent(page)}&page_size=${encodeURIComponent(page_size)}&sort_field=${encodeURIComponent(sort_field)}&sort_direction=${encodeURIComponent(sort_direction)}`,
      {
        method: "GET",
        headers,
      }, "SKILLS_ADMIN_REQUESTS_GET");
  } catch (error) {
    console.error("[SKILLS_ADMIN_REQUESTS_GET]", error);
    return NextResponse.json(
      { message: "We are currently experiencing heavy traffic. Please wait a moment and try again." },
      { status: 500 }
    );
  }
}