const PUBLIC_EXACT = new Set([
  "/login",
  "/api/user",
  "/api/auth/ldap/login",
  "/api/auth/ldap/logout",
  "/api/auth/ldap/me",
  "/idam-multiuser-test.html",
  "/icon.svg",
  "/favicon.ico",
]);

const PUBLIC_PREFIXES = [
  "/_next/",
  "/images/",
  "/fonts/",
  "/api/auth/ldap/",
  "/api/auth/saml/",
];

export function safeNextPath(raw: string | null | undefined): string {
  if (!raw) return "/";
  const value = raw.trim();
  if (!value.startsWith("/") || value.startsWith("//")) return "/";
  if (value.startsWith("/login")) return "/";
  if (value.includes("\\") || value.includes("://")) return "/";
  return value;
}

export function isPublicAuthPath(pathname: string): boolean {
  if (PUBLIC_EXACT.has(pathname)) return true;
  return PUBLIC_PREFIXES.some((prefix) => pathname.startsWith(prefix));
}
