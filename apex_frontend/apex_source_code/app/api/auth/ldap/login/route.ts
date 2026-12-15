import { NextRequest, NextResponse } from "next/server";
import { authenticateLdap } from "@/ldap/client";
import { isLdapLoginEnabled, ldapLoginDisabledMessage } from "@/ldap/config";
import { isValidUsername, sanitizeUsername } from "@/ldap/dn";
import { classifyLdapError, userFacingLdapMessage } from "@/ldap/errors";
import { publicLdapUser } from "@/ldap/map-user";
import { applyLdapSessionCookie, createLdapSessionToken } from "@/ldap/session";
import { LdapAuthError } from "@/ldap/types";
import { log } from "@/ldap/safe-log";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

export async function POST(request: NextRequest) {
  if (!isLdapLoginEnabled()) {
    return NextResponse.json(
      { error: ldapLoginDisabledMessage() },
      { status: 403 }
    );
  }

  try {
    const body = (await request.json().catch(() => null)) as {
      username?: unknown;
      password?: unknown;
    } | null;

    const username = sanitizeUsername(
      typeof body?.username === "string" ? body.username : ""
    );
    const password = typeof body?.password === "string" ? body.password : "";

    if (!username || !password) {
      throw new LdapAuthError(
        "bad_request",
        "Username and password are required.",
        400
      );
    }
    if (!isValidUsername(username)) {
      throw new LdapAuthError(
        "invalid_credentials",
        "Invalid username or password.",
        401
      );
    }

    const user = await authenticateLdap(username, password);
    const token = await createLdapSessionToken(user);
    const response = NextResponse.json({ user: publicLdapUser(user) });
    applyLdapSessionCookie(response, token, request);
    return response;
  } catch (error) {
    const mapped = classifyLdapError(error);
    log.error("LDAP login failed", mapped.code, mapped.message);
    return NextResponse.json(
      { error: userFacingLdapMessage(mapped) },
      { status: mapped.status }
    );
  }
}