import type { NextRequest } from "next/server";

/**
 * Central runtime security profile: development vs production (and optional staging).
 *
 * Env:
 * - APEX_APP_ENV: `development` | `staging` | `production` (recommended explicit override)
 *   If unset, uses NODE_ENV (`production` → production, else development).
 * - WFA_DEV_IMPERSONATION: `1`/`true`/`yes` to allow cookie-based user override;
 *   `0`/`false`/`no` to disable. In **production** this is always treated as **off** for security.
 * - APEX_ENFORCE_IDAM_APIS: `1`/`true` force IDAM feature checks on API routes, `0`/`false` turn them off
 *   (default: on in production, off in development unless set to 1).
 * - JWT_CLOCK_TOLERANCE_SECONDS: number (default 90 prod, 120 dev) — max skew for exp/nbf.
 */

import {
  WFA_DEV_COOKIE_NAME,
  sanitizeWfaDevUsername,
} from "@/lib/auth/wfa-identity";

export type AppRuntime = "development" | "staging" | "production";

function normalizeRuntime(raw: string | undefined): AppRuntime | null {
  const s = (raw ?? "").trim().toLowerCase();
  if (s === "development" || s === "dev") return "development";
  if (s === "staging" || s === "stage") return "staging";
  if (s === "production" || s === "prod") return "production";
  return null;
}

/** Explicit APEX_APP_ENV wins; else NODE_ENV. */
export function getAppRuntime(): AppRuntime {
  const explicit = normalizeRuntime(process.env.APEX_APP_ENV);
  if (explicit) return explicit;
  return process.env.NODE_ENV === "production" ? "production" : "development";
}

export function isProduction(): boolean {
  return getAppRuntime() === "production";
}

export function isStaging(): boolean {
  return getAppRuntime() === "staging";
}

export function isDevelopment(): boolean {
  return getAppRuntime() === "development";
}

/**
 * Akamai WFA dev cookie (`POST /api/dev/wfa-user`) — **never** in production.
 * Staging: only if WFA_DEV_IMPERSONATION=1 explicitly.
 * Development: default on unless WFA_DEV_IMPERSONATION=0.
 */
export function isWfaDevImpersonationEnabled(): boolean {
  if (isProduction()) {
    return false;
  }

  const raw = process.env.WFA_DEV_IMPERSONATION?.trim().toLowerCase();
  if (raw === "0" || raw === "false" || raw === "no") {
    return false;
  }
  if (raw === "1" || raw === "true" || raw === "yes") {
    return true;
  }

  if (isStaging()) {
    return false;
  }

  return true;
}

/** Resolve WFA / dev-cookie login for server routes (same rules as middleware). */
export function getProxyUserForRequest(request: NextRequest): string {
  let loginId =
    request.headers.get("x-proxy-remote-user") ||
    request.headers.get("X-Proxy-Remote-User") ||
    "";
  loginId = loginId.trim();
  if (!loginId && isWfaDevImpersonationEnabled()) {
    const fromCookie = sanitizeWfaDevUsername(
      request.cookies.get(WFA_DEV_COOKIE_NAME)?.value ?? null
    );
    if (fromCookie) loginId = fromCookie;
  }
  return loginId;
}

/**
 * When true, sensitive API routes reject requests unless IDAM allows the feature
 * (an unset IDAM URL counts as not allowed).
 * Default: production or staging = on; development = off unless APEX_ENFORCE_IDAM_APIS=1.
 */
export function enforceServerSideIdamFeatures(): boolean {
  if (envFlagFalse("APEX_ENFORCE_IDAM_APIS")) {
    return false;
  }
  // OLD: enforcement was off when no IDAM URL was set.
  // const idamBase = (process.env.NEXT_PUBLIC_API_BASE_URL_IDAM || "").trim();
  // if (!idamBase) {
  //   return false;
  // }
  if (isProduction() || isStaging()) {
    return true;
  }
  return envFlagTrue("APEX_ENFORCE_IDAM_APIS");
}

function envFlagTrue(name: string): boolean {
  const v = process.env[name]?.trim().toLowerCase();
  return v === "1" || v === "true" || v === "yes";
}

function envFlagFalse(name: string): boolean {
  const v = process.env[name]?.trim().toLowerCase();
  return v === "0" || v === "false" || v === "no";
}

/** JWT verify clock tolerance (seconds) — keep small vs token TTL. */
export function jwtClockToleranceSeconds(): number {
  const raw = process.env.JWT_CLOCK_TOLERANCE_SECONDS?.trim();
  if (raw && /^\d+$/.test(raw)) {
    const n = Math.min(600, Math.max(5, parseInt(raw, 10)));
    return n;
  }
  return isProduction() ? 90 : 120;
}

/** Production must not rely on client-inlined signing secret. */
export function jwtSigningUsesServerSecretOnly(): boolean {
  return isProduction() || envFlagTrue("APEX_JWT_SERVER_SIGNING_ONLY");
}

let _warnedJwtBypassProduction = false;

/**
 * When true, Next API routes skip `requireJWT` and prefer a freshly minted Bearer
 * (from `X-Session-Id` / `session_id` / `sessionId`) for backend proxying so Python
 * always sees a token signed with this server's `JWT_SECRET`.
 *
 * Set `APEX_JWT_BYPASS=1` (any environment, including production). Remove after
 * `JWT_SECRET` / `APEX_JWT_SECRET` / client tokens are aligned.
 */
export function jwtApiBypassEnabled(): boolean {
  if (!envFlagTrue("APEX_JWT_BYPASS")) {
    return false;
  }
  if (isProduction() && !_warnedJwtBypassProduction) {
    _warnedJwtBypassProduction = true;
    console.warn(
      "[apex] APEX_JWT_BYPASS=1 — Next API JWT checks are off; backend auth must match minted tokens (JWT_SECRET === APEX_JWT_SECRET) or disable Python JWT."
    );
  }
  return true;
}

/**
 * PDF Generation Security Configuration
 *
 * PDF generation can be resource-intensive and may pose security risks.
 * These functions control PDF generation capabilities based on environment.
 */

/**
 * Maximum PDF content size (in characters) for client-side generation
 * Prevents excessively large PDFs that could impact performance
 */
export function maxPdfContentSize(): number {
  const raw = process.env.MAX_PDF_CONTENT_SIZE?.trim();
  if (raw && /^\d+$/.test(raw)) {
    const n = parseInt(raw, 10);
    return n;
  }
  return isProduction() ? 100000 : 500000; // 100K in prod, 500K in dev
}

/**
 * Maximum PDF file size (in bytes) for downloads
 * Prevents excessively large PDF downloads
 */
export function maxPdfFileSize(): number {
  const raw = process.env.MAX_PDF_FILE_SIZE?.trim();
  if (raw && /^\d+$/.test(raw)) {
    const n = parseInt(raw, 10);
    return n;
  }
  return isProduction() ? 10 * 1024 * 1024 : 50 * 1024 * 1024; // 10MB in prod, 50MB in dev
}

/**
 * Whether PDF generation is enabled
 * Can be disabled in production for security or maintenance
 */
export function isPdfGenerationEnabled(): boolean {
  if (envFlagFalse("APEX_PDF_GENERATION_ENABLED")) {
    return false;
  }
  if (isProduction() && !envFlagTrue("APEX_PDF_GENERATION_ENABLED")) {
    return true; // Default to enabled in production
  }
  return true; // Default to enabled in development
}

/**
 * Whether backend PDF generation is required
 * When true, client-side PDF generation is disabled and only backend generation is allowed
 */
export function requireBackendPdfGeneration(): boolean {
  if (envFlagTrue("APEX_REQUIRE_BACKEND_PDF")) {
    return true;
  }
  if (isProduction()) {
    return true; // Default to backend-only in production for better security
  }
  return false; // Allow client-side in development
}

/**
 * Whether PDF preview is allowed
 * Can be disabled to prevent PDF content from being displayed in iframes
 */
export function isPdfPreviewEnabled(): boolean {
  if (envFlagFalse("APEX_PDF_PREVIEW_ENABLED")) {
    return false;
  }
  return true;
}

/**
 * Whether PDF downloads require authentication
 * When true, users must be authenticated to download PDFs
 */
export function requireAuthForPdfDownloads(): boolean {
  if (envFlagTrue("APEX_PDF_DOWNLOAD_REQUIRE_AUTH")) {
    return true;
  }
  if (isProduction()) {
    return true; // Default to auth-required in production
  }
  return false; // No auth required in development
}

/**
 * PDF content sanitization level
 * Controls how strictly PDF content is sanitized before generation
 */
export function pdfSanitizationLevel(): "none" | "basic" | "strict" {
  const raw = process.env.PDF_SANITIZATION_LEVEL?.trim().toLowerCase();
  if (raw === "none") return "none";
  if (raw === "basic") return "basic";
  if (raw === "strict") return "strict";

  return isProduction() ? "strict" : "basic";
}

/**
 * Whether to allow HTML content in PDFs
 * When false, HTML tags are stripped from PDF content
 */
export function allowHtmlInPdfs(): boolean {
  if (envFlagFalse("APEX_PDF_ALLOW_HTML")) {
    return false;
  }
  if (isProduction()) {
    return false; // Default to no HTML in production for security
  }
  return true; // Allow HTML in development
}

/**
 * Maximum number of PDF pages allowed in a single document
 * Prevents excessively long PDFs
 */
export function maxPdfPages(): number {
  const raw = process.env.MAX_PDF_PAGES?.trim();
  if (raw && /^\d+$/.test(raw)) {
    const n = parseInt(raw, 10);
    return Math.min(1000, Math.max(1, n)); // Cap at 1000 pages
  }
  return isProduction() ? 100 : 500; // 100 pages in prod, 500 in dev
}

/**
 * PDF generation timeout (in milliseconds)
 * Maximum time allowed for PDF generation before timing out
 */
export function pdfGenerationTimeout(): number {
  const raw = process.env.PDF_GENERATION_TIMEOUT?.trim();
  if (raw && /^\d+$/.test(raw)) {
    const n = parseInt(raw, 10);
    return Math.min(300000, Math.max(5000, n)); // Cap at 5 minutes, min 5 seconds
  }
  return isProduction() ? 60000 : 120000; // 60s in prod, 120s in dev
}

/**
 * Whether to log PDF generation activities
 * Helps with monitoring and debugging PDF-related issues
 */
export function logPdfGenerationActivities(): boolean {
  if (envFlagTrue("APEX_PDF_LOGGING_ENABLED")) {
    return true;
  }
  if (isProduction()) {
    return false; // Default to no logging in production for performance
  }
  return true; // Log in development
}

/**
 * PDF service endpoint for backend generation
 * Falls back to default API base URL if not specified
 */
export function getPdfServiceEndpoint(): string {
  const customEndpoint = process.env.PDF_SERVICE_ENDPOINT?.trim();
  if (customEndpoint) {
    return customEndpoint;
  }

  // Default to API base URL with /generate-pdf endpoint
  const apiBase = process.env.NEXT_PUBLIC_API_BASE_URL?.trim() || "http://localhost:9010";
  return `${apiBase}/generate-pdf`;
}

/**
 * Whether to enable PDF caching
 * When enabled, generated PDFs are cached to improve performance
 */
export function isPdfCachingEnabled(): boolean {
  if (envFlagFalse("APEX_PDF_CACHING_ENABLED")) {
    return false;
  }
  return true;
}

/**
 * PDF cache TTL (Time To Live) in seconds
 * How long generated PDFs are cached before regeneration
 */
export function pdfCacheTtl(): number {
  const raw = process.env.PDF_CACHE_TTL?.trim();
  if (raw && /^\d+$/.test(raw)) {
    const n = parseInt(raw, 10);
    return Math.min(86400, Math.max(300, n)); // Cap at 24 hours, min 5 minutes
  }
  return isProduction() ? 3600 : 600; // 1 hour in prod, 10 minutes in dev
}

/**
 * Whether to allow PDF exports from chat conversations
 * Controls whether users can export chat content as PDFs
 */
export function allowPdfExportFromChat(): boolean {
  if (envFlagFalse("APEX_PDF_EXPORT_ENABLED")) {
    return false;
  }
  return true;
}

/**
 * PDF export format options
 * Controls what formats are available for PDF exports
 */
export function getPdfExportFormats(): string[] {
  const raw = process.env.PDF_EXPORT_FORMATS?.trim();
  if (raw) {
    return raw.split(',').map(f => f.trim().toLowerCase()).filter(f => f);
  }

  return isProduction() ? ["a4", "letter"] : ["a4", "letter", "a5", "legal"];
}

/**
 * Whether to enable PDF watermarking
 * When enabled, PDFs include watermarks for security
 */
export function isPdfWatermarkingEnabled(): boolean {
  if (envFlagTrue("APEX_PDF_WATERMARK_ENABLED")) {
    return true;
  }
  if (isProduction()) {
    return true; // Default to watermarking in production
  }
  return false; // No watermarking in development
}

/**
 * PDF watermark text
 * Text to use for watermarking PDFs
 */
export function getPdfWatermarkText(): string {
  const customText = process.env.PDF_WATERMARK_TEXT?.trim();
  if (customText) {
    return customText;
  }

  return isProduction() ? "CONFIDENTIAL" : "DEVELOPMENT";
}

/**
 * Whether to enable PDF digital signatures
 * When enabled, PDFs are digitally signed for authenticity
 */
export function isPdfSigningEnabled(): boolean {
  if (envFlagFalse("APEX_PDF_SIGNING_ENABLED")) {
    return false;
  }
  return false; // Default to disabled for now
}

/**
 * PDF generation rate limiting
 * Controls how many PDFs can be generated per user in a time period
 */
export function getPdfRateLimits(): { limit: number; window: number } | null {
  if (envFlagFalse("APEX_PDF_RATE_LIMIT_ENABLED")) {
    return null;
  }

  const limitRaw = process.env.PDF_RATE_LIMIT?.trim();
  const windowRaw = process.env.PDF_RATE_LIMIT_WINDOW?.trim();

  if (limitRaw && windowRaw && /^\d+$/.test(limitRaw) && /^\d+$/.test(windowRaw)) {
    return {
      limit: parseInt(limitRaw, 10),
      window: parseInt(windowRaw, 10) * 60 * 1000 // Convert minutes to milliseconds
    };
  }

  return isProduction() ? { limit: 10, window: 60 * 60 * 1000 } : null; // 10 PDFs per hour in prod
}

/**
 * Whether to enable PDF access control
 * When enabled, PDF access is controlled based on user permissions
 */
export function isPdfAccessControlEnabled(): boolean {
  if (envFlagTrue("APEX_PDF_ACCESS_CONTROL_ENABLED")) {
    return true;
  }
  if (isProduction()) {
    return true; // Default to access control in production
  }
  return false; // No access control in development
}

/**
 * PDF access control rules
 * Defines which users/groups can access PDF features
 */
export function getPdfAccessControlRules(): Record<string, boolean> {
  const raw = process.env.PDF_ACCESS_CONTROL_RULES?.trim();
  if (raw) {
    try {
      const rules = JSON.parse(raw);
      if (typeof rules === 'object' && rules !== null) {
        return rules;
      }
    } catch {
      // Ignore JSON parse errors
    }
  }

  return {};
}

/**
 * Whether to enable PDF audit logging
 * When enabled, PDF generation and access is logged for audit purposes
 */
export function isPdfAuditLoggingEnabled(): boolean {
  if (envFlagTrue("APEX_PDF_AUDIT_LOGGING_ENABLED")) {
    return true;
  }
  if (isProduction()) {
    return true; // Default to audit logging in production
  }
  return false; // No audit logging in development
}
