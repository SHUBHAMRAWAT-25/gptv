import { SignJWT, jwtVerify } from "jose";
import { NextRequest, NextResponse } from "next/server";
import { publicLdapUser } from "@/ldap/map-user";
import type { LdapUser } from "@/ldap/types";
import { requireEnv } from "@/ldap/required-env";

export const LDAP_SESSION_COOKIE = "apex_ldap_session";

const LDAP_JWT_CLAIMS = {
  iss: "qsb-ldap",
  aud: "qsb",
} as const;

function secretKey(): Uint8Array {
  const secret = requireEnv("JWT_SECRET");
  if (secret.length < 32) {
    throw new Error("JWT_SECRET must be at least 32 characters for HS256.");
  }
  return new TextEncoder().encode(secret);
}

function sessionTtlSeconds(): number {
  const raw = process.env.JWT_EXPIRES_SEC?.trim() || "86400";
  const n = Number.parseInt(raw, 10);
  if (Number.isNaN(n) || n <= 0) return 86400;
  return n;
}

function cookieSecure(): boolean {
  // Allow cookies over HTTP for development and when accessing through port
  // This fixes the issue where cookies aren't set when accessing through localhost:3000
  return process.env.NODE_ENV === "production" && !process.env.NEXT_PUBLIC_COOKIE_DOMAIN?.includes("localhost");
}

export async function createLdapSessionToken(user: LdapUser): Promise<string> {
  const key = secretKey();
  const now = Math.floor(Date.now() / 1000);
  const exp = now + sessionTtlSeconds();
  const safeUser = publicLdapUser(user);

  return new SignJWT({ user: safeUser, authProvider: "ldap" })
    .setProtectedHeader({ alg: "HS256", typ: "JWT" })
    .setIssuedAt(now)
    .setNotBefore(now)
    .setExpirationTime(exp)
    .setSubject(safeUser.username)
    .setAudience(LDAP_JWT_CLAIMS.aud)
    .setIssuer(LDAP_JWT_CLAIMS.iss)
    .setJti(crypto.randomUUID())
    .sign(key);
}

export async function readLdapSessionToken(
  token: string
): Promise<LdapUser | null> {
  try {
    const { payload } = await jwtVerify(token, secretKey(), {
      issuer: LDAP_JWT_CLAIMS.iss,
      audience: LDAP_JWT_CLAIMS.aud,
      clockTolerance: "60s",
    });
    const user = payload.user;
    if (!user || typeof user !== "object") return null;
    const rec = user as Partial<LdapUser>;
    if (typeof rec.username !== "string" || !rec.username.trim()) return null;
    return publicLdapUser({
      id: String(rec.id || rec.username),
      username: rec.username.trim(),
      email: String(rec.email || ""),
      firstName: String(rec.firstName || ""),
      lastName: String(rec.lastName || ""),
      displayName: String(rec.displayName || rec.username),
      role: String(rec.role || "member"),
      authProvider: "ldap",
      dn: String(rec.dn || ""),
      department: String(rec.department || ""),
      title: String(rec.title || ""),
      telephone: String(rec.telephone || ""),
      employeeNumber: String(rec.employeeNumber || ""),
      groups: Array.isArray(rec.groups)
        ? rec.groups.filter((g): g is string => typeof g === "string")
        : [],
    });
  } catch {
    return null;
  }
}

export function applyLdapSessionCookie(
  response: NextResponse,
  token: string
): void {
  response.cookies.set(LDAP_SESSION_COOKIE, token, {
    httpOnly: true,
    secure: cookieSecure(),
    sameSite: "lax",
    path: "/",
    domain: process.env.NEXT_PUBLIC_COOKIE_DOMAIN || undefined,
    maxAge: sessionTtlSeconds(),
  });
}

export function clearLdapSessionCookie(response: NextResponse): void {
  response.cookies.set(LDAP_SESSION_COOKIE, "", {
    httpOnly: true,
    secure: cookieSecure(),
    sameSite: "lax",
    path: "/",
    domain: process.env.NEXT_PUBLIC_COOKIE_DOMAIN || undefined,
    maxAge: 0,
  });
}

export async function getLdapUserFromRequest(
  request: NextRequest
): Promise<LdapUser | null> {
  const token = request.cookies.get(LDAP_SESSION_COOKIE)?.value;
  if (!token) return null;
  return readLdapSessionToken(token);
}

export function applyLdapIdentityHeaders(
  headers: Headers,
  user: LdapUser
): void {
  headers.set("x-proxy-remote-user", user.username);
  headers.set("x-user-id", user.id || user.username);
  headers.set("x-user-name", user.displayName || user.username);
  if (user.email) headers.set("x-user-email", user.email);
}