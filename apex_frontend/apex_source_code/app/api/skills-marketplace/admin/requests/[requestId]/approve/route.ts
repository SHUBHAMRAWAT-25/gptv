import { NextRequest, NextResponse } from "next/server";
import { assertFeatureAllowed } from "@/lib/server/require-feature";
import { resolveApexBackendBaseUrl } from "@/lib/api/backend-url";
import { backendAuthHeaders, forwardJson } from "@/lib/api/proxy";

export const dynamic = "force-dynamic";
export const revalidate = 0;

const BACKEND_URL = resolveApexBackendBaseUrl();

export async function POST(
  req: NextRequest,
  { params: paramsPromise }: { params: Promise<{ requestId: string }> }
) {
  const params = await paramsPromise;
  try {
    const denied = await assertFeatureAllowed(req, "Marketplace");
    if (denied) return denied;

    const requestId = params.requestId;
    if (!requestId) {
      return NextResponse.json(
        { detail: "Missing requestId" },
        { status: 400 }
      );
    }

    // Get body
    const body = await req.json();
    const loginId = body.loginId;
    const sessionId = body.sessionId;
    const reviewNotes = body.review_notes || "";

    if (!loginId || !sessionId) {
      return NextResponse.json(
        { detail: "Missing loginId or sessionId" },
        { status: 400 }
      );
    }

    const headers = await backendAuthHeaders(req, "application/json");

    return await forwardJson(
      `${BACKEND_URL}/marketplace/skills/admin/requests/${requestId}/approve`,
      {
        method: "POST",
        headers,
        body: JSON.stringify({
          loginId,
          sessionId,
          review_notes: reviewNotes,
        }),
      }, "SKILLS_ADMIN_REQUESTS_APPROVE_POST");
  } catch (error) {
    console.error("[SKILLS_ADMIN_REQUESTS_APPROVE_POST]", error);
    return NextResponse.json(
      { message: "We are currently experiencing heavy traffic. Please wait a moment and try again." },
      { status: 500 }
    );
  }
}