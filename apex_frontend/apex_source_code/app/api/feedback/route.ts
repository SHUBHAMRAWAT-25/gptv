import { NextRequest, NextResponse } from "next/server";
import { API_PATHS } from "@/lib/config/constants";
import { requireJWT, getJWTFromRequest } from "@/lib/auth/jwt-middleware";

export const dynamic = "force-dynamic";

/**
 * Forwards chat feedback to the Python backend for persistence into the
 * Oracle ``feedback`` table.
 *
 * Body: { review, feedbackDetails, username, message_id }
 */
export async function POST(request: NextRequest) {
  const jwtError = await requireJWT(request);
  if (jwtError) {
    return jwtError;
  }

  let body: { review?: string; feedbackDetails?: string; username?: string; message_id?: string };
  try {
    body = await request.json();
  } catch {
    return NextResponse.json({ ok: false, error: "invalid json" }, { status: 400 });
  }

  const review = (body.review || "").trim();
  const feedbackDetails = body.feedbackDetails;
  const username = (body.username || "").trim();
  const message_id = (body.message_id || "").trim();

  const jwtToken = await getJWTFromRequest(request);
  const headers: HeadersInit = {
    "Content-Type": "application/json",
  };
  if (jwtToken) {
    headers["Authorization"] = `Bearer ${jwtToken}`;
  }

  try {
    const res = await fetch(API_PATHS.feedback, {
      method: "POST",
      headers,
      body: JSON.stringify({
        review,
        feedback_text: feedbackDetails,
        username,
        message_id,
      }),
    });
    const data = await res.json().catch(() => ({}));
    return NextResponse.json(data, { status: res.ok ? 200 : res.status });
  } catch (e) {
    const msg = e instanceof Error ? e.message : "feedback forward failed";
    return NextResponse.json({ ok: false, error: msg }, { status: 502 });
  }
}