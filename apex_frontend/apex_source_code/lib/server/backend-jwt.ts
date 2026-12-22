/**
 * JWT for proxying from Next.js Route Handlers to the Python APEX API.
 *
 * `getAuthToken` in api-client.ts returns null when `window` is undefined (server).
 * Browser flows usually obtain tokens via GET /api/jwt; we mirror that here using the
 * session id from the incoming request (query or X-Session-Id).
 */

import type { NextRequest } from "next/server";
import { generateJWT } from "@/lib/auth/jwt";
import { getJWTFromRequest } from "@/lib/auth/jwt-middleware";
import { jwtSubjectFromRequest } from "@/lib/server/jwt-subject";

const SESSION_UUID_RE =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;

function sessionIdFromRequest(req: NextRequest): string | null {
  const fromHeader =
    req.headers.get("x-session-id") || req.headers.get("X-Session-Id") || "";
  const fromQuery =
    req.nextUrl.searchParams.get("session_id") ||
    req.nextUrl.searchParams.get("sessionId") ||
    "";
  const raw = (fromHeader || fromQuery).trim();
  if (!raw || !SESSION_UUID_RE.test(raw)) {
    return null;
  }
  return raw;
}

/** Bearer token for Python APEX API (JWT-protected backend routes). */
export async function getBackendProxyJwt(req: NextRequest): Promise<string | null> {
  const forwarded = await getJWTFromRequest(req);
  if (forwarded) {
    return forwarded;
  }
  const sid = sessionIdFromRequest(req);
  if (!sid) {
    return null;
  }
  try {
    return await generateJWT(sid, {}, await jwtSubjectFromRequest(req));
  } catch {
    return null;
  }
}
