import { NextRequest, NextResponse } from "next/server";
import { getBackendProxyJwt } from "@/lib/server/backend-jwt";
import { assertFeatureAllowed } from "@/lib/server/require-feature";
import { resolveApexBackendBaseUrl } from "@/lib/backend-url";

export const dynamic = "force-dynamic";
export const revalidate = 0;

const BACKEND_URL = resolveApexBackendBaseUrl();

export async function GET(
  req: NextRequest,
  { params }: { params: Promise<{ id: string }> }
) {
  try {
    console.log("[MARKETPLACE_ADMIN_UPDATE_REQUEST_YAML_GET] Request received");

    const denied = await assertFeatureAllowed(req, "Marketplace");
    if (denied) return denied;

    const { id } = await params;
    const requestId = Number(id);
    if (!Number.isFinite(requestId) || requestId <= 0) {
      console.error("[MARKETPLACE_ADMIN_UPDATE_REQUEST_YAML_GET] Invalid request ID");
      return NextResponse.json(
        { message: "Invalid request ID" },
        { status: 400 }
      );
    }

    const { searchParams } = new URL(req.url);
    // Support both camelCase (loginId) and snake_case (login_id) for compatibility
    const loginId = searchParams.get("loginId") || searchParams.get("login_id");
    const sessionId = searchParams.get("sessionId") || searchParams.get("session_id");

    console.log("[MARKETPLACE_ADMIN_UPDATE_REQUEST_YAML_GET] Params:", { requestId, loginId, sessionId });

    if (!loginId || !sessionId) {
      console.error("[MARKETPLACE_ADMIN_UPDATE_REQUEST_YAML_GET] Missing loginId or sessionId");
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

    const backendUrl = `${BACKEND_URL}/marketplace/admin/update-requests/${requestId}/yaml?login_id=${encodeURIComponent(loginId)}&session_id=${encodeURIComponent(sessionId)}`;
    console.log("[MARKETPLACE_ADMIN_UPDATE_REQUEST_YAML_GET] Fetching from backend:", backendUrl);

    const backendRes = await fetch(backendUrl, {
      method: "GET",
      headers,
    });

    console.log("[MARKETPLACE_ADMIN_UPDATE_REQUEST_YAML_GET] Backend response status:", backendRes.status, backendRes.statusText);

    if (!backendRes.ok) {
      const errorData = await backendRes.json().catch(() => ({}));
      console.error("[MARKETPLACE_ADMIN_UPDATE_REQUEST_YAML_GET] Backend error response:", errorData);
      return NextResponse.json(
        errorData || { message: "Failed to download YAML file" },
        { status: backendRes.status }
      );
    }

    // Forward the response as-is (including headers like Content-Disposition)
    const data = await backendRes.arrayBuffer();
    const contentType = backendRes.headers.get('content-type') || 'application/x-yaml';
    const contentDisposition = backendRes.headers.get('content-disposition');

    const headersToForward: HeadersInit = {
      'content-type': contentType,
    };
    if (contentDisposition) {
      headersToForward['content-disposition'] = contentDisposition;
    }

    return new NextResponse(data, {
      status: backendRes.status,
      headers: headersToForward,
    });
  } catch (error) {
    console.error("[MARKETPLACE_ADMIN_UPDATE_REQUEST_YAML_GET] Error:", error);
    return NextResponse.json(
      { message: "Internal server error" },
      { status: 500 }
    );
  }
}