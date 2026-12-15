type HeaderLike = {
  get(name: string): string | null;
};

type RequestLike = {
  url?: string;
  headers: HeaderLike;
};

function parseExplicitCookieSecure(): boolean | null {
  const raw = process.env.COOKIE_SECURE?.trim().toLowerCase();
  if (raw === "true" || raw === "1") return true;
  if (raw === "false" || raw === "0") return false;
  return null;
}

function protocolFromHeaders(headers: HeaderLike): "https" | "http" | null {
  const forwardedProto = headers
    .get("x-forwarded-proto")
    ?.split(",")[0]
    ?.trim()
    .toLowerCase();
  if (forwardedProto === "https") return "https";
  if (forwardedProto === "http") return "http";

  const forwardedSsl = headers.get("x-forwarded-ssl")?.trim().toLowerCase();
  if (forwardedSsl === "on") return "https";

  const originOrReferer = headers.get("origin") || headers.get("referer");
  if (originOrReferer) {
    if (originOrReferer.startsWith("https://")) return "https";
    if (originOrReferer.startsWith("http://")) return "http";
  }

  return null;
}

function fallbackCookieSecure(): boolean {
  const baseUrl = process.env.NEXT_PUBLIC_BASE_URL?.trim().toLowerCase();
  if (baseUrl) {
    return baseUrl.startsWith("https://");
  }
  return false;
}

/**
 * Determine whether cookies should carry the `Secure` attribute.
 *
 * Unlike `NODE_ENV === "production"`, this checks the actual request protocol
 * (including `X-Forwarded-Proto`) so production builds served over plain HTTP
 * can still set and clear session cookies, while HTTPS deployments still get
 * `Secure` cookies automatically.
 *
 * Set `COOKIE_SECURE=true` or `COOKIE_SECURE=false` to explicitly override.
 */
export function shouldUseSecureCookies(request?: RequestLike): boolean {
  const explicit = parseExplicitCookieSecure();
  if (explicit !== null) return explicit;

  if (request) {
    const headerProto = protocolFromHeaders(request.headers);
    if (headerProto !== null) return headerProto === "https";

    if (request.url) {
      if (request.url.startsWith("https://")) return true;
      if (request.url.startsWith("http://")) return false;
    }
  }

  return fallbackCookieSecure();
}

export function shouldUseSecureCookiesFromHeaders(headers: HeaderLike): boolean {
  const explicit = parseExplicitCookieSecure();
  if (explicit !== null) return explicit;

  const headerProto = protocolFromHeaders(headers);
  if (headerProto !== null) return headerProto === "https";

  return fallbackCookieSecure();
}
