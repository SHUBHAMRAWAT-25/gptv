/**
 * Who the backend token should be issued for: the signed-in user, resolved on the server in the
 * same order as /api/user, so the token 'sub' matches the 'user' the browser sends to /chat.
 * Returns undefined when nobody is signed in, which keeps the JWT_SUBJECT / "apex-nsegpt" default.
 */
import type { NextRequest } from "next/server";
import { getLdapUserFromRequest } from "@/ldap/session";

export async function jwtSubjectFromRequest(request: NextRequest): Promise<string | undefined> {
  try {
    const user = await getLdapUserFromRequest(request);
    if (user?.username) return user.username;
  } catch {
    // Missing JWT_SECRET or a malformed cookie: treat as not signed in.
  }
  // The proxy header can be forged unless a login proxy sets it, so it must be switched on
  // explicitly (unlike /api/user, this value ends up inside a signed token).
  if ((process.env.WFA_LOGIN_ENABLED || "").trim().toLowerCase() === "true") {
    return request.headers.get("x-proxy-remote-user")?.trim() || undefined;
  }
  return undefined;
}
