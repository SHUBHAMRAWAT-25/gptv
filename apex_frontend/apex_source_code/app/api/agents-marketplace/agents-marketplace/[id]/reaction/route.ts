import { NextRequest, NextResponse } from "next/server";
import { assertFeatureAllowed } from "@/lib/server/require-feature";
import { resolveApexBackendBaseUrl } from "@/lib/api/backend-url";
import { backendAuthHeaders, forwardJsonOrError } from "@/lib/api/proxy";

export const dynamic = "force-dynamic";
export const revalidate = 0;

const BACKEND_URL = resolveApexBackendBaseUrl();

export async function POST(
  req: NextRequest,
  { params }: { params: Promise<{ id: string }> }
) {
  try {
    const denied = await assertFeatureAllowed(req, "Marketplace");
    if (denied) return denied;

    const { id } = await params;
    const agentId = Number(id);

    if (!Number.isFinite(agentId) || agentId <= 0) {
      return NextResponse.json(
        { message: "Invalid agent id" },
        { status: 400 }
      );
    }

    const body = await req.json().catch(() => ({}));
    const reaction = body?.reaction;

    if (reaction !== "like" && reaction !== "dislike") {
      return NextResponse.json(
        { message: "Reaction must be like or dislike" },
        { status: 400 }
      );
    }

    // Get loginId from API header or request
    let loginId = req.headers.get("x-login-id") || "";
    
    // Get sessionId from cookies or headers
    let sessionId = req.headers.get("x-session-id") || "";
    
    if (!loginId || !sessionId) {
      return NextResponse.json(
        { message: "Missing loginId or sessionId" },
        { status: 400 }
      );
    }

    const headers = await backendAuthHeaders(req, "application/json");

    // Build query params
    const queryParams = new URLSearchParams({
      reaction_type: reaction,
      login_id: loginId,
      session_id: sessionId,
    });

    return await forwardJsonOrError(
      `${BACKEND_URL}/marketplace/agents/${agentId}/reaction?${queryParams.toString()}`,
      {
        method: "POST",
        headers,
      }, { message: "Failed to update reaction" });
  } catch (error) {
    console.error("[MARKETPLACE_REACTION_POST]", error);
    return NextResponse.json(
      { message: "Internal server error" },
      { status: 500 }
    );
  }
}
