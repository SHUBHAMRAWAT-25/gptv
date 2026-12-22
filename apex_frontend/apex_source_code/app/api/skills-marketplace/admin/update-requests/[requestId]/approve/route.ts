import { NextRequest, NextResponse } from "next/server";
import { assertFeatureAllowed } from "@/lib/server/require-feature";
import { resolveApexBackendBaseUrl } from "@/lib/api/backend-url";
import { backendAuthHeaders, forwardJson } from "@/lib/api/proxy";

export const dynamic = "force-dynamic";
export const revalidate = 0;

const BACKEND_URL = resolveApexBackendBaseUrl();

export async function POST(req: NextRequest) {
  try {
    const denied = await assertFeatureAllowed(req, "Marketplace");
    if (denied) return denied;

    // Get request ID from URL
    const requestId = req.nextUrl.pathname.split('/').pop();
    if (!requestId) {
      return NextResponse.json(
        { detail: "Missing requestId" },
        { status: 400 }
      );
    }

    // Get query parameters
    const searchParams = req.nextUrl.searchParams;
    const loginId = searchParams.get("loginId");
    const sessionId = searchParams.get("sessionId");
    const reviewNotes = searchParams.get("review_notes");

    if (!loginId || !sessionId) {
      return NextResponse.json(
        { detail: "Missing loginId or sessionId" },
        { status: 400 }
      );
    }

    const headers = await backendAuthHeaders(req, "application/json");

    return await forwardJson(
      `${BACKEND_URL}/marketplace/admin/update-requests/${requestId}/approve`,
      {
        method: "POST",
        headers,
        body: JSON.stringify({
          loginId,
          sessionId,
          review_notes: reviewNotes || "",
        }),
      }, "SKILLS_ADMIN_UPDATE_REQUESTS_APPROVE_POST");
  } catch (error) {
    console.error("[SKILLS_ADMIN_UPDATE_REQUESTS_APPROVE_POST]", error);
    return NextResponse.json(
      { message: "We are currently experiencing heavy traffic. Please wait a moment and try again." },
      { status: 500 }
    );
  }
}