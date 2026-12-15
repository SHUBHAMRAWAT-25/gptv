import { NextRequest, NextResponse } from "next/server";
import { getBackendProxyJwt } from "@/lib/server/backend-jwt";
import { assertFeatureAllowed } from "@/lib/server/require-feature";
import { resolveApexBackendBaseUrl } from "@/lib/backend-url";

export const dynamic = "force-dynamic";
export const revalidate = 0;

const BACKEND_URL = resolveApexBackendBaseUrl();

export async function GET(req: NextRequest, { params: paramsPromise }: { params: Promise<{ requestId: string }> }) {
  const params = await paramsPromise;
  try {
    const denied = await assertFeatureAllowed(req, "Marketplace");
    if (denied) return denied;

    // Get request ID from params
    const requestId = params.requestId;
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

    if (!loginId || !sessionId) {
      return NextResponse.json(
        { detail: "Missing loginId or sessionId" },
        { status: 400 }
      );
    }

    const jwtToken = await getBackendProxyJwt(req);
    const headers: HeadersInit = {};
    if (jwtToken) {
      headers["Authorization"] = `Bearer ${jwtToken}`;
    }

    const backendRes = await fetch(
      `${BACKEND_URL}/marketplace/skills/admin/requests/${requestId}/markdown?login_id=${encodeURIComponent(loginId)}&session_id=${encodeURIComponent(sessionId)}`,
      {
        method: "GET",
        headers,
      }
    );

    if (!backendRes.ok) {
      const errorData = await backendRes.json().catch(() => ({}));
      console.error("[SKILLS_ADMIN_REQUESTS_MARKDOWN_GET] Backend error:", errorData);
      return NextResponse.json(
        { message: "We are currently experiencing heavy traffic. Please wait a moment and try again." },
        { status: backendRes.status }
      );
    }

    // Return the file stream directly
    const data = await backendRes.blob();
    return new NextResponse(data, {
      headers: {
        "Content-Disposition": backendRes.headers.get("Content-Disposition") || 'attachment; filename="skill.md"',
        "Content-Type": "text/markdown",
      },
    });
  } catch (error) {
    console.error("[SKILLS_ADMIN_REQUESTS_MARKDOWN_GET]", error);
    return NextResponse.json(
      { message: "We are currently experiencing heavy traffic. Please wait a moment and try again." },
      { status: 500 }
    );
  }
}