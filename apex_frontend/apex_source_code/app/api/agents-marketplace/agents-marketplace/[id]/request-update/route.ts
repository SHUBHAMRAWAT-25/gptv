import { NextRequest, NextResponse } from "next/server";
import { assertFeatureAllowed } from "@/lib/server/require-feature";
import { resolveApexBackendBaseUrl } from "@/lib/api/backend-url";
import { backendAuthHeaders, forwardJsonOrError } from "@/lib/api/proxy";

export const dynamic = "force-dynamic";
export const revalidate = 0;

const BACKEND_URL = resolveApexBackendBaseUrl();

/**
 * POST /api/agents-marketplace/[id]/request-update
 * User submits an update request for an existing approved agent with YAML file upload
 */
export async function POST(
  req: NextRequest,
  { params }: { params: Promise<{ id: string }> }
) {
  try {
    const denied = await assertFeatureAllowed(req, "Marketplace");
    if (denied) return denied;

    const { id: agentId } = await params;
    const { searchParams } = new URL(req.url);
    const loginId = searchParams.get("loginId");
    const sessionId = searchParams.get("sessionId");

    if (!loginId) {
      return NextResponse.json(
        { message: "Missing loginId" },
        { status: 400 }
      );
    }

    // Get form data with YAML file
    const formData = await req.formData();
    
    // Create new FormData to send to backend with all the same fields
    const backendFormData = new FormData();
    
    // Copy all form fields
    for (const [key, value] of formData.entries()) {
      backendFormData.append(key, value);
    }

    const headers = await backendAuthHeaders(req);

    return await forwardJsonOrError(
      `${BACKEND_URL}/marketplace/agents/${agentId}/request-update-multipart?login_id=${encodeURIComponent(loginId)}&session_id=${encodeURIComponent(sessionId || "")}`,
      {
        method: "POST",
        headers,
        body: backendFormData,
      }, { message: "Failed to submit update request" });
  } catch (error) {
    console.error("[AGENTS_MARKETPLACE_REQUEST_UPDATE_POST]", error);
    return NextResponse.json(
      { message: "Internal server error" },
      { status: 500 }
    );
  }
}
