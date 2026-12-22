import { NextRequest, NextResponse } from "next/server";
import { clearLdapSessionCookie } from "@/ldap/session";
import {
  SAML_NAME_ID_COOKIE,
  SAML_SESSION_INDEX_COOKIE,
  clearSamlLogoutCookies,
} from "@/lib/auth/saml-cookies";
import { createIdp, createSp } from "@/lib/auth/saml";

export const dynamic = "force-dynamic";
export const runtime = "nodejs";

function localLogout(req: NextRequest) {
  const response = NextResponse.redirect(new URL("/login", req.nextUrl.origin));
  clearLdapSessionCookie(response, req);
  clearSamlLogoutCookies(response, req);
  return response;
}

export async function GET(req: NextRequest) {
  const nameid = req.cookies.get(SAML_NAME_ID_COOKIE)?.value;
  const sessionIndex = req.cookies.get(SAML_SESSION_INDEX_COOKIE)?.value ?? "";

  if (!nameid) {
    return localLogout(req);
  }

  try {
    const sp = createSp(req.nextUrl.origin);
    const idp = createIdp();
    const { context } = sp.createLogoutRequest(
      idp,
      "redirect",
      { logoutNameID: nameid, sessionIndex },
    );
    const location = context?.toString();
    if (!location) {
      return localLogout(req);
    }
    return new Response(null, {
      status: 302,
      headers: { Location: location },
    });
  } catch (err) {
    console.error("SAML logout error:", err);
    return localLogout(req);
  }
}
