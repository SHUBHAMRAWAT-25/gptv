import { NextRequest, NextResponse } from "next/server";
import { clearLdapSessionCookie } from "@/ldap/session";
import { safeNextPath } from "@/ldap/paths";
import { clearSamlLogoutCookies, hasSamlSession } from "@/lib/auth/saml-cookies";

export const dynamic = "force-dynamic";

function logoutResponse(request: NextRequest, asJson: boolean): NextResponse {
  if (hasSamlSession(request)) {
    if (asJson) {
      return NextResponse.json({
        success: true,
        samlLogout: true,
        redirectTo: "/api/auth/saml/logout",
      });
    }
    return NextResponse.redirect(
      new URL("/api/auth/saml/logout", request.nextUrl.origin)
    );
  }

  const next = safeNextPath(request.nextUrl.searchParams.get("next"));
  const loginUrl = new URL("/login", request.nextUrl.origin);
  if (next !== "/") loginUrl.searchParams.set("next", next);

  const response = asJson
    ? NextResponse.json({ success: true, redirectTo: "/login" })
    : NextResponse.redirect(loginUrl);
  clearLdapSessionCookie(response, request);
  clearSamlLogoutCookies(response, request);
  return response;
}

export async function GET(request: NextRequest) {
  return logoutResponse(request, false);
}

export async function POST(request: NextRequest) {
  return logoutResponse(request, true);
}