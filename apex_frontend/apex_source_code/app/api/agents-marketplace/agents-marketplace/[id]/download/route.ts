import { NextRequest, NextResponse } from "next/server";
import { getBackendProxyJwt } from "@/lib/server/backend-jwt";
import { assertFeatureAllowed } from "@/lib/server/require-feature";
import { resolveApexBackendBaseUrl } from "@/lib/backend-url";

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
    const agentId = parseInt(id, 10) as number;

    if (isNaN(agentId) || agentId <= 0) {
      return NextResponse.json(
        { message: "Invalid agent id" },
        { status: 400 }
      );
    }

    // Get loginId and sessionId from headers
    const loginId = req.headers.get("x-login-id") || "";
    const sessionId = req.headers.get("x-session-id") || "";

    if (!loginId || !sessionId) {
      return NextResponse.json(
        { message: "Missing loginId or sessionId" },
        { status: 400 }
      );
    }

    const jwtToken = await getBackendProxyJwt(req);
    const headers: Record<string, string> = {};
    if (jwtToken) {
      headers["Authorization"] = `Bearer ${jwtToken}`;
    }

    // Build query params
    const queryParams = new URLSearchParams({
      login_id: loginId,
      session_id: sessionId,
    });

    const backendRes = await fetch(
      `${BACKEND_URL}/agents/${agentId}/download?${queryParams.toString()}`,
      {
        method: "POST",
        headers,
      }
    );

    if (!backendRes.ok) {
      const errorData = await backendRes.json().catch(() => ({}));
      console.error("[MARKETPLACE_DOWNLOAD_POST] Backend error:", errorData);
      return NextResponse.json(
        { message: "Failed to download agent", details: errorData },
        { status: backendRes.status }
      );
    }

    // Clone the response to read both headers and body
    const contentDisposition = backendRes.headers.get("content-disposition") || "";
    const contentType = backendRes.headers.get("content-type") || "application/x-yaml";

    // Return the response directly without consuming the blob
    // This ensures proper streaming of the file content
    return new NextResponse(backendRes.body, {
      status: 200,
      headers: {
        "Content-Type": contentType,
        "Content-Disposition": contentDisposition,
      },
    });
  } catch (error) {
    console.error("[MARKETPLACE_DOWNLOAD_POST]", error);
    return NextResponse.json(
      { message: "Internal server error" },
      { status: 500 }
    );
  }
}
