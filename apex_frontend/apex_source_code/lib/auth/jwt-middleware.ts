// JWT validation middleware for Next.js API routes
import { NextRequest, NextResponse } from "next/server";
import { jwtApiBypassEnabled } from "@/lib/config/app-security-config";
import { validateJWT, extractBearerToken, generateJWT, validatePdfJWT, generatePdfJWT, hasPdfPermission, arePdfOperationsEnabled } from "./jwt";
import { jwtSubjectFromRequest } from "@/lib/server/jwt-subject";

const SESSION_UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;

function sessionIdFromRequest(request: NextRequest): string | null {
  const fromHeader =
    request.headers.get("x-session-id") || request.headers.get("X-Session-Id") || "";
  const fromQuery =
    request.nextUrl.searchParams.get("session_id") ||
    request.nextUrl.searchParams.get("sessionId") ||
    "";
  const raw = (fromHeader || fromQuery)?.trim?.();
  if (!raw || !(SESSION_UUID_RE as any).test(raw)) {
    return null;
  }
  return raw;
}

/**
 * Validate JWT token from Authorization header
 * Returns the validated token payload and sessionId, or null if invalid
 */
export async function validateRequestJWT(request: NextRequest): Promise<{
  payload: any;
  sessionId: string;
} | null> {
  const authHeader = request.headers.get('Authorization');
  const token = extractBearerToken(authHeader);

  if (!token) {
    return null;
  }

  return await validateJWT(token);
}

/**
 * Validate PDF-specific JWT token from Authorization header
 * Returns the validated token payload with PDF claims, or null if invalid
 */
export async function validateRequestPdfJWT(request: NextRequest): Promise<{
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
  const authHeader = request.headers.get('Authorization');
  const token = extractBearerToken(authHeader);

  if (!token) {
    return null;
  }

  return await validatePdfJWT(token);
}

/**
 * Middleware function to validate JWT on API routes
 * Returns null if valid, or a NextResponse with error if invalid
 */
export async function requireJWT(request: NextRequest): Promise<NextResponse | null> {
  if (jwtApiBypassEnabled()) {
    return null;
  }

  const validation = await validateRequestJWT(request);

  if (!validation) {
    return NextResponse.json(
      { success: false, message: "Unauthorized: Missing or invalid JWT token" },
      { status: 401 }
    );
  }

  return null; // Valid token, continue
}

/**
 * Middleware function to validate PDF-specific JWT on API routes
 * Returns null if valid, or a NextResponse with error if invalid
 */
export async function requirePdfJWT(request: NextRequest): Promise<NextResponse | null> {
  if (jwtApiBypassEnabled()) {
    return null;
  }

  const validation = await validateRequestPdfJWT(request);

  if (!validation) {
    return NextResponse.json(
      { success: false, message: "Unauthorized: Missing or invalid PDF JWT token" },
      { status: 401 }
    );
  }

  return null; // Valid token, continue
}

/**
 * Middleware function to validate PDF-specific JWT and check for specific permission
 * Returns null if valid and has permission, or a NextResponse with error if invalid or lacks permission
 */
export async function requirePdfPermission(
  request: NextRequest,
  requiredPermission: string
): Promise<NextResponse | null> {
  if (jwtApiBypassEnabled()) {
    return null;
  }

  const validation = await validateRequestPdfJWT(request);

  if (!validation) {
    return NextResponse.json(
      { success: false, message: "Unauthorized: Missing or invalid PDF JWT token" },
      { status: 401 }
    );
  }

  const hasPermission = await hasPdfPermission(
    extractBearerToken(request.headers.get('Authorization')) || '',
    requiredPermission
  );

  if (!hasPermission) {
    return NextResponse.json(
      {
        success: false,
        message: `Forbidden: Missing required PDF permission: ${requiredPermission}`
      },
      { status: 403 }
    );
  }

  return null; // Valid token with required permission, continue
}

/**
 * Middleware function to validate PDF-specific JWT and check if PDF operations are enabled
 * Returns null if valid and PDF operations are enabled, or a NextResponse with error if invalid or PDF operations disabled
 */
export async function requirePdfOperationsEnabled(request: NextRequest): Promise<NextResponse | null> {
  if (jwtApiBypassEnabled()) {
    return null;
  }

  const validation = await validateRequestPdfJWT(request);

  if (!validation) {
    return NextResponse.json(
      { success: false, message: "Unauthorized: Missing or invalid PDF JWT token" },
      { status: 401 }
    );
  }

  const pdfOperationsEnabled = await arePdfOperationsEnabled(
    extractBearerToken(request.headers.get('Authorization')) || ''
  );

  if (!pdfOperationsEnabled) {
    return NextResponse.json(
      {
        success: false,
        message: "Forbidden: PDF operations are not enabled for this session"
      },
      { status: 403 }
    );
  }

  return null; // Valid token with PDF operations enabled, continue
}

/**
 * Get JWT token from request for forwarding to backend.
 * When `APEX_JWT_BYPASS=1`, prefer minting from session id so Python receives a token
 * signed with this process's `JWT_SECRET` (avoids forwarding a stale/wrong client Bearer).
 */
export async function getJWTFromRequest(request: NextRequest): Promise<string | null> {
  const authHeader = request.headers.get("Authorization");
  const bearer = extractBearerToken(authHeader);

  if (jwtApiBypassEnabled()) {
    const sid = sessionIdFromRequest(request);
    if (sid) {
      try {
        return await generateJWT(sid, {}, await jwtSubjectFromRequest(request));
      } catch {
        /* fall through to bearer */
      }
    }
    if (bearer) {
      return bearer;
    }
    return null;
  }

  if (bearer) {
    return bearer;
  }
  return null;
}

/**
 * Get PDF JWT token from request for forwarding to backend.
 * When `APEX_JWT_BYPASS=1`, prefer minting from session id with PDF permissions.
 */
export async function getPdfJWTFromRequest(request: NextRequest): Promise<string | null> {
  const authHeader = request.headers.get("Authorization");
  const bearer = extractBearerToken(authHeader);

  if (jwtApiBypassEnabled()) {
    const sid = sessionIdFromRequest(request);
    if (sid) {
      try {
        return await generatePdfJWT(sid, undefined, {}, await jwtSubjectFromRequest(request));
      } catch {
        /* fall through to bearer */
      }
    }
    if (bearer) {
      return bearer;
    }
    return null;
  }

  if (bearer) {
    return bearer;
  }
  return null;
}

/**
 * Middleware function to validate JWT and extract session ID
 * Useful for routes that need the session ID but don't require full JWT validation
 */
export async function extractSessionId(request: NextRequest): Promise<string | null> {
  const authHeader = request.headers.get('Authorization');
  const token = extractBearerToken(authHeader);

  if (!token) {
    return sessionIdFromRequest(request);
  }

  const validation = await validateJWT(token);
  return validation?.sessionId || sessionIdFromRequest(request);
}
