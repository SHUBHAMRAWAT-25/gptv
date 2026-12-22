import { NextRequest, NextResponse } from "next/server";
import { backendAuthHeaders } from "@/lib/api/proxy";
import { assertFeatureAllowed } from "@/lib/server/require-feature";
import { resolveApexBackendBaseUrl } from "@/lib/api/backend-url";

export const dynamic = "force-dynamic";
export const revalidate = 0;

const BACKEND_URL = resolveApexBackendBaseUrl();

export async function GET(req: NextRequest) {
  try {
    const denied = await assertFeatureAllowed(req, "Marketplace");
    if (denied) return denied;

    const { searchParams } = new URL(req.url);
    const category = searchParams.get("category");
    const q = searchParams.get("q");
    const page = searchParams.get("page") || "1";
    const limit = searchParams.get("limit") || "20";
    const login_id = searchParams.get("login_id");
    const session_id = searchParams.get("session_id");
    const sort = searchParams.get("sort");
    const order = searchParams.get("order");

    // Build backend URL
    const backendParams = new URLSearchParams();
    if (category) backendParams.set("category", category);
    if (q) backendParams.set("q", q);
    if (login_id) backendParams.set("login_id", login_id);
    if (session_id) backendParams.set("session_id", session_id);
    backendParams.set("page", page);
    backendParams.set("limit", limit);
    if (sort) backendParams.set("sort", sort);
    if (order) backendParams.set("order", order);

    const headers = await backendAuthHeaders(req, "application/json");

    console.log("[MARKETPLACE_AGENTS_GET] Backend URL:", `${BACKEND_URL}/agents-marketplace?${backendParams.toString()}`);
    console.log("[MARKETPLACE_AGENTS_GET] Headers:", headers);
    console.log("[MARKETPLACE_AGENTS_GET] JWT Token present:", "Authorization" in headers);

    const backendRes = await fetch(
      `${BACKEND_URL}/agents-marketplace?${backendParams.toString()}`,
      {
        method: "GET",
        headers,
      }
    );

    console.log("[MARKETPLACE_AGENTS_GET] Backend response status:", backendRes.status);

    if (!backendRes.ok) {
      const errorData = await backendRes.json().catch(() => ({}));
      console.error("[MARKETPLACE_AGENTS_GET] Backend error:", errorData);
      return NextResponse.json(
        { message: "We are currently experiencing heavy traffic. Please wait a moment and try again." },
        { status: backendRes.status }
      );
    }

    const data = await backendRes.json();

    return NextResponse.json(data, {
      headers: {
        "Cache-Control": "no-store, no-cache, must-revalidate, proxy-revalidate"
      }
    });
  } catch (error) {
    console.error("[MARKETPLACE_AGENTS_GET]", error);
    return NextResponse.json(
      { message: "We are currently experiencing heavy traffic. Please wait a moment and try again." },
      { status: 500 }
    );
  }
}
