import { NextRequest, NextResponse } from "next/server";
import { getBackendProxyJwt } from "@/lib/server/backend-jwt";
import { assertFeatureAllowed } from "@/lib/server/require-feature";
import { resolveApexBackendBaseUrl } from "@/lib/backend-url";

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

    const jwtToken = await getBackendProxyJwt(req);
    const headers: HeadersInit = {
      "Content-Type": "application/json",
    };
    if (jwtToken) {
      headers["Authorization"] = `Bearer ${jwtToken}`;
    }

    const backendRes = await fetch(
      `${BACKEND_URL}/marketplace/skills/admin/requests/${requestId}/approve`,
      {
        method: "POST",
        headers,
        body: JSON.stringify({
          loginId,
          sessionId,
          review_notes: reviewNotes,
        }),
      }
    );

    if (!backendRes.ok) {
      const errorData = await backendRes.json().catch(() => ({}));
      console.error("[SKILLS_ADMIN_REQUESTS_APPROVE_POST] Backend error:", errorData);
      return NextResponse.json(
        { message: "We are currently experiencing heavy traffic. Please wait a moment and try again." },
        { status: backendRes.status }
      );
    }

    const data = await backendRes.json();
    return NextResponse.json(data);
  } catch (error) {
    console.error("[SKILLS_ADMIN_REQUESTS_APPROVE_POST]", error);
    return NextResponse.json(
      { message: "We are currently experiencing heavy traffic. Please wait a moment and try again." },
      { status: 500 }
    );
  }
}