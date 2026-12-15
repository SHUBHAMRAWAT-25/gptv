import { NextRequest, NextResponse } from 'next/server';
import { isWfaLoginEnabled } from '@/ldap/config';
import { getLdapUserFromRequest } from '@/ldap/session';
import type { LdapUser } from '@/ldap/types';

// Force dynamic rendering since we use headers
export const dynamic = 'force-dynamic';

/**
 * API route to get the user login ID.
 *
 * Resolution priority:
 *   1. LDAP session cookie (`apex_ldap_session`) set by /api/auth/ldap/login —
 *      the user who actually signed in on the login page.
 *   2. WFA proxy header `X-Proxy-Remote-User` (production identity injection).
 *   3. Local development fallback (env var or 'testuser').
 */
export async function GET(request: NextRequest) {
  // 1) Prefer the authenticated LDAP session. Wrapped in try/catch so a
  //    missing JWT_SECRET or a malformed cookie can never break this route.
  let ldapUser: LdapUser | null = null;
  try {
    ldapUser = await getLdapUserFromRequest(request);
  } catch (error) {
    console.error("Error reading LDAP session in /api/user:", error);
  }

  if (ldapUser && ldapUser.username) {
    const result = {
      success: true,
      loginId: ldapUser.username,
      authSource: 'ldap',
    };

    console.log("[API RESPONSE] /api/user (source: ldap-session)", result);

    return NextResponse.json(result);
  }

  // 2) Fall back to the WFA proxy header (real production identity injection)
  const wfaLoginId = request.headers.get('x-proxy-remote-user') ||
                     request.headers.get('X-Proxy-Remote-User') ||
                     null;

  if (isWfaLoginEnabled() && wfaLoginId) {
    const result = {
      success: true,
      loginId: wfaLoginId,
      authSource: 'wfa',
    };

    console.log("[API RESPONSE] /api/user (source: wfa-header)", result);

    return NextResponse.json(result);
  }

  // 3) Local development fallback: use environment variable or default test user.
  //    This is NOT a real authentication — it is only a convenience for local dev.
  if (process.env.NODE_ENV === 'development') {
    const devLoginId = process.env.NEXT_PUBLIC_IDAM_DEV_LOGIN ||
                       process.env.NEXT_PUBLIC_IDAM_FALLBACK_USER ||
                       'testuser';
    const result = {
      success: true,
      loginId: devLoginId,
      authSource: 'dev-fallback',
    };

    console.log("[API RESPONSE] /api/user (source: dev-fallback)", result);

    return NextResponse.json(result);
  }

  // 4) No authentication source available
  const result = {
    success: true,
    loginId: "User",
    authSource: 'none',
  };

  console.log("[API RESPONSE] /api/user (source: none)", result);

  return NextResponse.json(result);
}
