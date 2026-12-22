import { NextRequest, NextResponse } from "next/server";
import {
  WFA_DEV_COOKIE_NAME,
  sanitizeWfaDevUsername,
  isWfaDevImpersonationEnabled,
} from "@/lib/auth/wfa-dev-user";
import { shouldUseSecureCookies } from "@/lib/auth/cookie-security";

export const dynamic = "force-dynamic";

/**
 * POST: set httpOnly cookie so middleware can inject x-proxy-remote-user (dev / opt-in).
 * DELETE: clear cookie.
 * Disabled in production unless WFA_DEV_IMPERSONATION=1 (for staging that mimics WFA).
 */
export async function POST(request: NextRequest) {
  if (!isWfaDevImpersonationEnabled()) {
    return NextResponse.json(
      { error: "WFA dev impersonation is disabled" },
      { status: 403 }
    );
  }

  let body: unknown;
  try {
    body = await request.json();
  } catch {
    return NextResponse.json({ error: "Invalid JSON" }, { status: 400 });
  }

  const raw =
    typeof body === "object" &&
    body !== null &&
    "username" in body &&
    typeof (body as { username: unknown }).username === "string"
      ? (body as { username: string }).username
      : "";
  const username = sanitizeWfaDevUsername(raw);

  if (!username) {
    return NextResponse.json(
      { error: "Invalid username (use letters, digits, . @ + - only, max 256)" },
      { status: 400 }
    );
  }

  const res = NextResponse.json({ success: true, username });
  res.cookies.set(WFA_DEV_COOKIE_NAME, username, {
    httpOnly: true,
    secure: shouldUseSecureCookies(request),
    sameSite: "lax",
    path: "/",
    maxAge: 60 * 60 * 8,
  });
  return res;
}

export async function DELETE(request: NextRequest) {
  if (!isWfaDevImpersonationEnabled()) {
    return NextResponse.json(
      { error: "WFA dev impersonation is disabled" },
      { status: 403 }
    );
  }
  const res = NextResponse.json({ success: true, cleared: true });
  res.cookies.set(WFA_DEV_COOKIE_NAME, "", {
    httpOnly: true,
    secure: shouldUseSecureCookies(request),
    sameSite: "lax",
    path: "/",
    maxAge: 0,
  });
  return res;
}
