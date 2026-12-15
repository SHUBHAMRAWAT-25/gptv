import { NextRequest, NextResponse } from "next/server";
import { getBackendProxyJwt } from "@/lib/server/backend-jwt";
import { assertFeatureAllowed } from "@/lib/server/require-feature";
import { resolveApexBackendBaseUrl } from "@/lib/backend-url";

export const dynamic = "force-dynamic";
export const revalidate = 0;

const BACKEND_URL = resolveApexBackendBaseUrl();

/**
 * POST /api/agents-marketplace/admin/update-requests/[id]/approve
 * Admin approves an agent update request
 */
export async function POST(
  req: NextRequest,
  { params }: { params: Promise<{ id: string }> }
) {
  try {
    const denied = await assertFeatureAllowed(req, "Marketplace");
    if (denied) return denied;

    const { id: requestId } = await params;
    const { searchParams } = new URL(req.url);
    const loginId = searchParams.get("loginId");
    const sessionId = searchParams.get("sessionId");
    const action = searchParams.get("action") || "approve"; // 'approve' or 'reject'

    if (!loginId || !sessionId) {
      return NextResponse.json(
        { message: "Missing loginId or sessionId" },
        { status: 400 }
      );
    }

    // Get review notes from request body if provided
    const body = await req.json().catch(() => ({}));
    const reviewNotes = body?.review_notes;

    const jwtToken = await getBackendProxyJwt(req);
    const headers: HeadersInit = {};
    if (jwtToken) {
      headers["Authorization"] = `Bearer ${jwtToken}`;
    }

    // Determine the action endpoint
    const endpoint = action === "reject" ? "reject" : "approve";
    const url = new URL(
      `${BACKEND_URL}/marketplace/admin/update-requests/${requestId}/${endpoint}`
    );
    url.searchParams.set("login_id", loginId);
    url.searchParams.set("session_id", sessionId);
    if (reviewNotes) {
      url.searchParams.set("review_notes", reviewNotes);
    }

    const backendRes = await fetch(url.toString(), {
      method: "POST",
      headers,
    });

    if (!backendRes.ok) {
      const errorData = await backendRes.json().catch(() => ({}));
      return NextResponse.json(
        errorData || { message: `Failed to ${endpoint} update request` },
        { status: backendRes.status }
      );
    }

    const data = await backendRes.json();
    return NextResponse.json(data);
  } catch (error) {
    console.error("[AGENTS_MARKETPLACE_ADMIN_UPDATE_REQUEST_ACTION_POST]", error);
    return NextResponse.json(
      { message: "Internal server error" },
      { status: 500 }
    );
  }
}
