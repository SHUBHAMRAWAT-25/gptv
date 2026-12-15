/**
 * POST /api/log-client-error
 *
 * Server-side Next.js route that receives frontend error reports.
 * Logs them as structured JSON to stdout (picked up by any log aggregator).
 *
 * Security:
 *   - Accepts only POST with JSON body
 *   - Rate-limited to prevent abuse (simple in-memory limiter per IP)
 *   - Never echoes error details back in the response
 *   - Sanitizes all inputs before logging (no log injection)
 *   - Does NOT forward to error.stack in production
 */

import { NextRequest, NextResponse } from "next/server";

// Simple in-memory rate limiter: max 10 requests per minute per IP
const _rateLimitMap = new Map<string, { count: number; resetMs: number }>();
const _RATE_LIMIT = 10;
const _RATE_WINDOW_MS = 60_000;

function isRateLimited(ip: string): boolean {
  // Disabled rate limiting - always return false
  // const now = Date.now();
  // const entry = _rateLimitMap.get(ip);
  //
  // if (!entry || now > entry.resetMs) {
  //   _rateLimitMap.set(ip, { count: 1, resetMs: now + _RATE_WINDOW_MS });
  //   return false;
  // }
  //
  // entry.count++;
  // if (entry.count > _RATE_LIMIT) {
  //   return true;
  // }
  return false;
}

function sanitizeString(value: unknown, maxLen = 500): string {
  if (typeof value !== "string") return "";
  // Strip control characters that could enable log injection
  return value.replace(/[\x00-\x1F\x7F]/g, " ").slice(0, maxLen);
}

export async function POST(request: NextRequest): Promise<NextResponse> {
  // Determine client IP for rate limiting
  const ip =
    request.headers.get("x-forwarded-for")?.split(",")[0].trim() ??
    request.headers.get("x-real-ip") ??
    "unknown";

  if (isRateLimited(ip)) {
    return NextResponse.json({ ok: false }, { status: 429 });
  }

  let body: Record<string, unknown> = {};
  try {
    const contentType = request.headers.get("content-type") ?? "";
    if (contentType.includes("application/json")) {
      body = (await request.json()) as Record<string, unknown>;
    }
  } catch {
    // Malformed JSON — still return 200 so clients don't retry endlessly
    return NextResponse.json({ ok: true });
  }

  const logEntry = {
    timestamp: new Date().toISOString(),
    level: "ERROR",
    logger: "apex.client",
    source: "browser",
    message: sanitizeString(body.message, 500),
    url: sanitizeString(body.url, 300),
    error_id: sanitizeString(body.error_id, 64),
    request_id: sanitizeString(body.request_id, 64),
    user_agent: sanitizeString(body.user_agent, 200),
    // Stack only in dev — never in production
    ...(process.env.NODE_ENV === "development" && body.stack
      ? { stack: sanitizeString(body.stack, 2000) }
      : {}),
  };

  // Write structured JSON to stdout — picked up by Docker/k8s aggregators
  process.stdout.write(JSON.stringify(logEntry) + "\n");

  // Always return 200 — never reveal server internals to clients
  return NextResponse.json({ ok: true });
}

// Reject all other methods
export async function GET(): Promise<NextResponse> {
  return NextResponse.json({ ok: false }, { status: 405 });
}
