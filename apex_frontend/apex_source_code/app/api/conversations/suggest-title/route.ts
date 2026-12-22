import { NextRequest, NextResponse } from "next/server";
import { resolveApexBackendBaseUrl } from "@/lib/api/backend-url";
import { requireJWT, getJWTFromRequest } from "@/lib/auth/jwt-middleware";

const API_BASE_URL = resolveApexBackendBaseUrl();

export async function POST(request: NextRequest) {
  try {
    const jwtError = await requireJWT(request);
    if (jwtError) {
      return jwtError;
    }

    const jwtToken = await getJWTFromRequest(request);
    const body = await request.json();

    const headers: HeadersInit = {
      "Content-Type": "application/json",
    };
    if (jwtToken) {
      headers.Authorization = `Bearer ${jwtToken}`;
    }

    const response = await fetch(`${API_BASE_URL}/conversations/suggest-title`, {
      method: "POST",
      headers,
      body: JSON.stringify(body),
    });

    const data = await response.json().catch(() => null);

    if (!response.ok) {
      const msg =
        typeof data === "object" && data && "detail" in data
          ? JSON.stringify(data)
          : await response.text().catch(() => "");
      console.error("[CONVERSATIONS_SUGGEST_TITLE] Backend error:", msg);
      return NextResponse.json(
        { success: false, message: "We are currently experiencing heavy traffic. Please wait a moment and try again." },
        { status: response.status }
      );
    }

    return NextResponse.json({ success: true, title: (data as { title?: string })?.title ?? "" });
  } catch (error) {
    console.error("[CONVERSATIONS_SUGGEST_TITLE] Error:", error);
    return NextResponse.json({ success: false, message: "We are currently experiencing heavy traffic. Please wait a moment and try again." }, { status: 500 });
  }
}
