import { NextRequest, NextResponse } from "next/server";
import { ldapLoginBypassStatus } from "@/lib/auth/auth-methods";
import { sanitizeUsername } from "@/ldap/dn";
import { publicLdapUser } from "@/ldap/map-user";
import { applyLdapSessionCookie, createLdapSessionToken } from "@/ldap/session";
import type { LdapUser } from "@/ldap/types";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

function syntheticBypassUser(username: string): LdapUser {
  return {
    id: username,
    username,
    email: `${username}@local.dev`,
    firstName: "Dev",
    lastName: "User",
    displayName: username,
    role: "member",
    authProvider: "ldap",
    dn: `cn=${username},dc=local,dc=dev`,
    department: "Engineering",
    title: "Developer",
    telephone: "",
    employeeNumber: "",
    groups: [],
  };
}

/** Dev-only session cookie — gated by LDAP_LOGIN_BYPASS in .env.local. */
export async function POST(request: NextRequest) {
  const bypass = ldapLoginBypassStatus();
  if (!bypass.enabled) {
    return NextResponse.json(
      { error: "LDAP login bypass is disabled." },
      { status: 403 }
    );
  }

  try {
    const body = (await request.json().catch(() => null)) as {
      username?: unknown;
    } | null;
    const fromBody =
      typeof body?.username === "string"
        ? sanitizeUsername(body.username)
        : "";
    const username = fromBody || bypass.defaultUser;
    if (!username) {
      return NextResponse.json(
        { error: "Username is required." },
        { status: 400 }
      );
    }

    const user = syntheticBypassUser(username);
    const token = await createLdapSessionToken(user);
    const response = NextResponse.json({ user: publicLdapUser(user) });
    applyLdapSessionCookie(response, token, request);
    return response;
  } catch (error) {
    const message =
      error instanceof Error ? error.message : "Bypass sign-in failed.";
    return NextResponse.json({ error: message }, { status: 500 });
  }
}