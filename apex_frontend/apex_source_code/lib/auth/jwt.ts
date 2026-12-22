// JWT utility for generating and validating tokens (jose).
// Signing runs on the server only (GET /api/jwt). Production uses server-only JWT_SECRET.
import { SignJWT, jwtVerify } from "jose";
import {
  jwtClockToleranceSeconds,
  jwtSigningUsesServerSecretOnly,
} from "@/lib/config/app-security-config";
import { JWT_TTL_SECONDS } from "@/lib/config/constants";

function getSigningSecretKey(): Uint8Array {
  const serverFirst = [process.env.JWT_SECRET, process.env.APEX_JWT_SECRET, process.env.NEXT_PUBLIC_JWT_SECRET];
  if (jwtSigningUsesServerSecretOnly()) {
    const raw =
      process.env.JWT_SECRET?.trim() ||
      process.env.APEX_JWT_SECRET?.trim() ||
      "";
    if (!raw) {
      throw new Error(
        "Production requires JWT_SECRET or APEX_JWT_SECRET (server-only). Do not rely on NEXT_PUBLIC_JWT_SECRET in production."
      );
    }
    return new TextEncoder().encode(raw);
  }
  for (const s of serverFirst) {
    const t = s?.trim();
    if (t) return new TextEncoder().encode(t);
  }
  throw new Error(
    "Set JWT_SECRET, APEX_JWT_SECRET, or NEXT_PUBLIC_JWT_SECRET in .env.local for signing (development)."
  );
}

/**
 * Verification (API routes only): try each distinct secret. Next.js sometimes exposes
 * JWT_SECRET reliably in Node while NEXT_PUBLIC_* is missing or stale — that caused
 * intermittent ERR_JWS_SIGNATURE_VERIFICATION_FAILED.
 */
function getVerificationSecretKeys(): Uint8Array[] {
  const seen = new Set<string>();
  const keys: Uint8Array[] = [];
  for (const raw of [
    process.env.JWT_SECRET,
    process.env.APEX_JWT_SECRET,
    process.env.NEXT_PUBLIC_JWT_SECRET,
  ]) {
    const s = raw?.trim();
    if (!s || seen.has(s)) continue;
    seen.add(s);
    keys.push(new TextEncoder().encode(s));
  }
  if (keys.length === 0) {
    throw new Error(
      "Set JWT_SECRET and/or NEXT_PUBLIC_JWT_SECRET in .env.local (same value as APEX_JWT_SECRET)."
    );
  }
  return keys;
}

// JWT Claims — overridable via environment variables so different deployments
// can use different audiences/issuers without a code change.
const JWT_CLAIMS = {
  sub: process.env.JWT_SUBJECT ?? "apex-nsegpt",
  aud: process.env.JWT_AUDIENCE ?? "nsegpt",
  iss: process.env.JWT_ISSUER ?? "apex",
} as const;

// Permissions array
const PERMISSIONS = ["read", "write"] as const;

// PDF-specific permissions
const PDF_PERMISSIONS = [
  "pdf:generate",
  "pdf:download",
  "pdf:preview",
  "pdf:export",
  "pdf:watermark",
  "pdf:sign",
  "pdf:access_control",
  "pdf:audit_logging",
  "pdf:caching"
] as const;

/**
 * Generate a JWT token for the current session
 * Token is generated once per session and reused for all API calls
 *
 * @param sessionId - The session ID to use as jti claim
 * @param additionalClaims - Optional additional claims to include in the token
 * @param subject - Signed-in user for the sub claim (server-verified); default used when absent
 * @returns JWT token string
 */
export async function generateJWT(
  sessionId: string,
  additionalClaims: Record<string, any> = {},
  subject?: string
): Promise<string> {
  const now = Math.floor(Date.now() / 1000); // Current timestamp in seconds

  const token = await new SignJWT({
    permissions: PERMISSIONS,
    ...additionalClaims,
  })
    .setProtectedHeader({ alg: 'HS256', typ: 'JWT' })
    .setIssuedAt(now) // iat
    .setNotBefore(now) // nbf (same as iat)
    .setExpirationTime(now + JWT_TTL_SECONDS) // exp
    .setSubject(subject || JWT_CLAIMS.sub) // sub
    .setAudience(JWT_CLAIMS.aud) // aud
    .setIssuer(JWT_CLAIMS.iss) // iss
    .setJti(sessionId) // jti (sessionId, not random UUID)
    .sign(getSigningSecretKey());

  return token;
}

/**
 * Generate a JWT token with PDF-specific permissions
 * Token is generated once per session and reused for all API calls
 *
 * @param sessionId - The session ID to use as jti claim
 * @param pdfPermissions - PDF-specific permissions to include
 * @param pdfClaims - PDF-specific claims to include
 * @returns JWT token string
 */
export async function generatePdfJWT(
  sessionId: string,
  pdfPermissions: string[] = [...PDF_PERMISSIONS],
  pdfClaims: Record<string, any> = {},
  subject?: string
): Promise<string> {
  const now = Math.floor(Date.now() / 1000); // Current timestamp in seconds

  const token = await new SignJWT({
    permissions: [...PERMISSIONS, ...pdfPermissions],
    pdfOperationsEnabled: true,
    ...pdfClaims,
  })
    .setProtectedHeader({ alg: 'HS256', typ: 'JWT' })
    .setIssuedAt(now) // iat
    .setNotBefore(now) // nbf (same as iat)
    .setExpirationTime(now + JWT_TTL_SECONDS) // exp
    .setSubject(subject || JWT_CLAIMS.sub) // sub
    .setAudience(JWT_CLAIMS.aud) // aud
    .setIssuer(JWT_CLAIMS.iss) // iss
    .setJti(sessionId) // jti (sessionId, not random UUID)
    .sign(getSigningSecretKey());

  return token;
}

/**
 * Validate a JWT token
 * 
 * @param token - The JWT token to validate
 * @returns Decoded payload if valid, null if invalid
 */
export async function validateJWT(token: string): Promise<{
  payload: any;
  sessionId: string;
} | null> {
  let lastError: unknown;
  for (const key of getVerificationSecretKeys()) {
    try {
      const tol = jwtClockToleranceSeconds();
      const { payload } = await jwtVerify(token, key, {
        issuer: JWT_CLAIMS.iss,
        audience: JWT_CLAIMS.aud,
        clockTolerance: tol,
      });

      const sessionId = payload.jti as string;
      if (!sessionId) {
        console.error("JWT validation failed: jti claim missing");
        return null;
      }

      return {
        payload,
        sessionId,
      };
    } catch (error) {
      lastError = error;
    }
  }
  console.error("JWT validation failed:", lastError);
  if (isJwsSignatureVerificationFailed(lastError)) {
    console.error(
      "[JWT] Signature mismatch: this process tried JWT_SECRET, APEX_JWT_SECRET, and NEXT_PUBLIC_JWT_SECRET " +
        "(distinct values). None matched the token. Fix: set the same server secret in PM2/runtime as on the " +
        "instance that issued the token (GET /api/jwt). If the caller is a monitor, mint a fresh token from /api/jwt " +
        "with a valid X-Session-Id — static Bearer strings from another env will always fail."
    );
  }
  return null;
}

function isJwsSignatureVerificationFailed(e: unknown): boolean {
  return (
    typeof e === "object" &&
    e !== null &&
    "code" in e &&
    (e as { code: string }).code === "ERR_JWS_SIGNATURE_VERIFICATION_FAILED"
  );
}

/**
 * Extract Bearer token from Authorization header
 *
 * @param authHeader - The Authorization header value
 * @returns Token string or null
 */
export function extractBearerToken(authHeader: string | null): string | null {
  if (!authHeader) {
    return null;
  }

  if (!authHeader.startsWith('Bearer ')) {
    return null;
  }

  return authHeader.substring(7); // Remove "Bearer " prefix
}

/**
 * Validate a JWT token and extract PDF-specific claims
 *
 * @param token - The JWT token to validate
 * @returns Decoded payload with PDF claims if valid, null if invalid
 */
export async function validatePdfJWT(token: string): Promise<{
  payload: any;
  sessionId: string;
  pdfClaims: {
    permissions?: string[];
    pdfOperationsEnabled?: boolean;
    maxPdfSize?: number;
    maxPdfPages?: number;
    allowedPdfFormats?: string[];
  };
} | null> {
  let lastError: unknown;
  for (const key of getVerificationSecretKeys()) {
    try {
      const tol = jwtClockToleranceSeconds();
      const { payload } = await jwtVerify(token, key, {
        issuer: JWT_CLAIMS.iss,
        audience: JWT_CLAIMS.aud,
        clockTolerance: tol,
      });

      const sessionId = payload.jti as string;
      if (!sessionId) {
        console.error("JWT validation failed: jti claim missing");
        return null;
      }

      const pdfClaims = {
        permissions: payload.permissions as string[] | undefined,
        pdfOperationsEnabled: payload.pdfOperationsEnabled as boolean | undefined,
        maxPdfSize: payload.maxPdfSize as number | undefined,
        maxPdfPages: payload.maxPdfPages as number | undefined,
        allowedPdfFormats: payload.allowedPdfFormats as string[] | undefined,
      };

      return {
        payload,
        sessionId,
        pdfClaims,
      };
    } catch (error) {
      lastError = error;
    }
  }
  console.error("JWT validation failed:", lastError);
  if (isJwsSignatureVerificationFailed(lastError)) {
    console.error(
      "[JWT] Signature mismatch: this process tried JWT_SECRET, APEX_JWT_SECRET, and NEXT_PUBLIC_JWT_SECRET " +
        "(distinct values). None matched the token. Fix: set the same server secret in PM2/runtime as on the " +
        "instance that issued the token (GET /api/jwt). If the caller is a monitor, mint a fresh token from /api/jwt " +
        "with a valid X-Session-Id — static Bearer strings from another env will always fail."
    );
  }
  return null;
}

/**
 * Check if a JWT token has PDF-specific permissions
 *
 * @param token - The JWT token to check
 * @param requiredPermission - The required PDF permission
 * @returns True if the token has the required permission, false otherwise
 */
export async function hasPdfPermission(token: string, requiredPermission: string): Promise<boolean> {
  const validation = await validatePdfJWT(token);

  if (!validation) {
    return false;
  }

  const permissions = validation.pdfClaims.permissions || [];
  return Array.isArray(permissions) && permissions.includes(requiredPermission);
}

/**
 * Check if a JWT token has PDF operations enabled
 *
 * @param token - The JWT token to check
 * @returns True if PDF operations are enabled, false otherwise
 */
export async function arePdfOperationsEnabled(token: string): Promise<boolean> {
  const validation = await validatePdfJWT(token);

  if (!validation) {
    return false;
  }

  return validation.pdfClaims.pdfOperationsEnabled !== false;
}

/**
 * Get PDF-specific claims from a JWT token
 *
 * @param token - The JWT token to extract claims from
 * @returns PDF claims or null if token is invalid
 */
export async function getPdfClaimsFromToken(token: string): Promise<{
  permissions?: string[];
  pdfOperationsEnabled?: boolean;
  maxPdfSize?: number;
  maxPdfPages?: number;
  allowedPdfFormats?: string[];
} | null> {
  const validation = await validatePdfJWT(token);

  if (!validation) {
    return null;
  }

  return validation.pdfClaims;
}

/**
 * Generate a JWT token with PDF-specific claims
 *
 * @param sessionId - The session ID to use as jti claim
 * @param pdfConfig - PDF-specific configuration
 * @returns JWT token string
 */
export async function generateJWTWithPdfClaims(
  sessionId: string,
  pdfConfig: {
    permissions?: string[];
    pdfOperationsEnabled?: boolean;
    maxPdfSize?: number;
    maxPdfPages?: number;
    allowedPdfFormats?: string[];
  } = {}
): Promise<string> {
  const now = Math.floor(Date.now() / 1000); // Current timestamp in seconds

  const token = await new SignJWT({
    permissions: PERMISSIONS,
    ...pdfConfig,
  })
    .setProtectedHeader({ alg: 'HS256', typ: 'JWT' })
    .setIssuedAt(now) // iat
    .setNotBefore(now) // nbf (same as iat)
    .setExpirationTime(now + JWT_TTL_SECONDS) // exp
    .setSubject(JWT_CLAIMS.sub) // sub
    .setAudience(JWT_CLAIMS.aud) // aud
    .setIssuer(JWT_CLAIMS.iss) // iss
    .setJti(sessionId) // jti (sessionId, not random UUID)
    .sign(getSigningSecretKey());

  return token;
}



