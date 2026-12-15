import { NextRequest, NextResponse } from "next/server";
import { getBackendProxyJwt } from "@/lib/server/backend-jwt";
import { assertFeatureAllowed } from "@/lib/server/require-feature";
import { resolveApexBackendBaseUrl } from "@/lib/backend-url";

export const dynamic = "force-dynamic";
export const revalidate = 0;

const BACKEND_URL = resolveApexBackendBaseUrl();

export async function GET(req: NextRequest) {
  try {
    const denied = await assertFeatureAllowed(req, "Marketplace");
    if (denied) return denied;

    const { searchParams } = new URL(req.url);
    const loginId = searchParams.get("loginId");
    const sessionId = searchParams.get("sessionId");

    if (!loginId || !sessionId) {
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

    const backendRes = await fetch(
      `${BACKEND_URL}/marketplace/admin/admins?login_id=${encodeURIComponent(loginId)}&session_id=${encodeURIComponent(sessionId)}`,
      {
        method: "GET",
        headers,
      }
    );

    if (!backendRes.ok) {
      const errorData = await backendRes.json().catch(() => ({}));
      console.error("[MARKETPLACE_ADMIN_ADMINS_GET] Backend error:", errorData);
      return NextResponse.json(
        { message: "We are currently experiencing heavy traffic. Please wait a moment and try again." },
        { status: backendRes.status }
      );
    }

    const data = await backendRes.json();
    return NextResponse.json(data);
  } catch (error) {
    console.error("[MARKETPLACE_ADMIN_ADMINS_GET]", error);
    return NextResponse.json(
      { message: "We are currently experiencing heavy traffic. Please wait a moment and try again." },
      { status: 500 }
    );
  }
}

export async function POST(req: NextRequest) {
  try {
    const denied = await assertFeatureAllowed(req, "Marketplace");
    if (denied) return denied;

    const body = await req.json().catch(() => ({}));
    const loginId = body?.loginId;
    const sessionId = body?.sessionId;
    const name = body?.name;
    const username = body?.username;

    if (!loginId || !sessionId || !name || !username) {
      return NextResponse.json(
        { message: "Missing required fields" },
        { status: 400 }
      );
    }

    const jwtToken = await getBackendProxyJwt(req);
    const headers: HeadersInit = { "Content-Type": "application/json" };
    if (jwtToken) {
      headers["Authorization"] = `Bearer ${jwtToken}`;
    }

    const backendRes = await fetch(`${BACKEND_URL}/marketplace/admin/admins`, {
      method: "POST",
      headers,
      body: JSON.stringify({
        login_id: loginId,
        session_id: sessionId,
        name,
        username,
      }),
    });

    if (!backendRes.ok) {
      const errorData = await backendRes.json().catch(() => ({}));
      console.error("[MARKETPLACE_ADMIN_ADMINS_POST] Backend error:", errorData);
      return NextResponse.json(
        { message: "We are currently experiencing heavy traffic. Please wait a moment and try again." },
        { status: backendRes.status }
      );
    }

    const data = await backendRes.json();
    return NextResponse.json(data);
  } catch (error) {
    console.error("[MARKETPLACE_ADMIN_ADMINS_POST]", error);
    return NextResponse.json(
      { message: "We are currently experiencing heavy traffic. Please wait a moment and try again." },
      { status: 500 }
    );
  }
}
