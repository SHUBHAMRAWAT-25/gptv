import { NextRequest, NextResponse } from "next/server";
import { shouldUseSecureCookies } from "@/lib/auth/cookie-security";

export const SAML_NAME_ID_COOKIE = "saml_name_id";
export const SAML_SESSION_INDEX_COOKIE = "saml_session_index";

function cookieBase(request?: Request | NextRequest) {
  return {
    httpOnly: true,
    secure: shouldUseSecureCookies(request),
    sameSite: "lax" as const,
    path: "/",
  };
}

export function hasSamlSession(request: NextRequest): boolean {
  return Boolean(request.cookies.get(SAML_NAME_ID_COOKIE)?.value);
}

export function applySamlLogoutCookies(
  response: NextResponse,
  nameID: string,
  sessionIndex: string,
  request?: Request | NextRequest
): void {
  const maxAge = 60 * 60;
  const base = cookieBase(request);
  response.cookies.set(SAML_NAME_ID_COOKIE, nameID, { ...base, maxAge });
  response.cookies.set(SAML_SESSION_INDEX_COOKIE, sessionIndex, {
    ...base,
    maxAge,
  });
}

export function clearSamlLogoutCookies(
  response: NextResponse,
  request?: Request | NextRequest
): void {
  const base = cookieBase(request);
  response.cookies.set(SAML_NAME_ID_COOKIE, "", { ...base, maxAge: 0 });
  response.cookies.set(SAML_SESSION_INDEX_COOKIE, "", {
    ...base,
    maxAge: 0,
  });
}
