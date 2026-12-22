import { NextRequest, NextResponse } from "next/server";
import { clearLdapSessionCookie } from "@/ldap/session";
import { clearSamlLogoutCookies } from "@/lib/auth/saml-cookies";
import { createIdp, createSp, samlBaseUrl } from "@/lib/auth/saml";

export const dynamic = "force-dynamic";
export const runtime = "nodejs";

export async function GET(req: NextRequest) {
  try {
    const sp = createSp(req.nextUrl.origin);
    const idp = createIdp();
    await sp.parseLogoutResponse(idp, "redirect", {
      query: Object.fromEntries(req.nextUrl.searchParams.entries()),
    });
  } catch (err) {
    console.error("Logout response parse error:", err);
  }

  const response = NextResponse.redirect(new URL("/login", samlBaseUrl(req.nextUrl.origin)));
  clearLdapSessionCookie(response, req);
  clearSamlLogoutCookies(response, req);
  return response;
}
