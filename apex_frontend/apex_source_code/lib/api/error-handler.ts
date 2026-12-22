/**
 * Global error handling utilities for the application.
 *
 * This module provides centralized error handling that:
 * - Never exposes technical error details (stack traces, database errors, etc.) to users
 * - Shows user-friendly messages: "We are currently experiencing heavy traffic. Please wait a moment and try again."
 * - Logs full error details on the server for debugging purposes
 * - Includes request IDs in HTTP headers for tracking errors
 * - Provides developer utilities to extract and log error details
 */

import { NextResponse } from "next/server";

// Environment flag to control error detail exposure
const IS_DEVELOPMENT = process.env.NODE_ENV === "development";

// Shown only for true overload / temporary unavailability (e.g. 503), not every failure.
export const USER_FRIENDLY_ERROR_MESSAGE =
  "We are currently experiencing heavy traffic. Please wait a moment and try again.";

const _UNSAFE_USER_MESSAGE = [/traceback/i, /file "/i, /upload file api error/i];

/** Whether a string is safe to show in the UI (no stack traces, reasonable length). */
export function isSafeUserFacingMessage(text: string): boolean {
  const t = text.trim();
  if (!t || t.length > 500) return false;
  return !_UNSAFE_USER_MESSAGE.some((p) => p.test(t));
}

/** Default user copy by HTTP status — heavy-traffic wording only for 503. */
export function messageForHttpStatus(status: number): string {
  if (status === 401) return "Your session has expired. Please log in again.";
  if (status === 403) return "You do not have permission to perform this action.";
  if (status === 404) return "The requested resource was not found.";
  if (status === 429) return "Too many requests. Please wait a moment and try again.";
  if (status === 503) return USER_FRIENDLY_ERROR_MESSAGE;
  if (status >= 500) return "The server encountered an error. Please try again.";
  if (status >= 400) return "The request could not be completed. Please check your input and try again.";
  return "An unexpected error occurred. Please try again.";
}

export function extractMessageFromBackendPayload(body: Record<string, unknown>): string | null {
  if (typeof body.message === "string" && isSafeUserFacingMessage(body.message)) {
    return body.message.trim();
  }
  if (typeof body.detail === "string" && isSafeUserFacingMessage(body.detail)) {
    return body.detail.trim();
  }
  if (Array.isArray(body.detail)) {
    const msgs = body.detail
      .map((e) =>
        e && typeof e === "object" && "msg" in e ? String((e as { msg: unknown }).msg) : ""
      )
      .filter((m) => m && isSafeUserFacingMessage(m));
    if (msgs.length) return msgs.join(", ");
  }
  return null;
}

/** Parse FastAPI / Apex JSON error bodies from raw response text. */
export function parseBackendErrorText(errorText: string): string | null {
  if (!errorText.trim()) return null;
  try {
    const body = JSON.parse(errorText) as Record<string, unknown>;
    return extractMessageFromBackendPayload(body);
  } catch {
    return isSafeUserFacingMessage(errorText) ? errorText.trim() : null;
  }
}

// PDF-specific error messages
export const PDF_ERROR_MESSAGES = {
  GENERATION_FAILED: "PDF generation failed. Please try again.",
  PREVIEW_FAILED: "Unable to preview PDF. Please try again.",
  DOWNLOAD_FAILED: "PDF download failed. Please try again.",
  SIZE_LIMIT: "PDF file is too large. Please reduce the content and try again.",
  PAGE_LIMIT: "PDF has too many pages. Please reduce the content and try again.",
  CONVERSION_FAILED: "PDF conversion failed. Please try again.",
  SERVICE_UNAVAILABLE: "PDF service is currently unavailable. Please try again later.",
  AUTH_REQUIRED: "Authentication is required to generate PDFs.",
  RATE_LIMIT: "Too many PDF requests. Please wait a moment and try again.",
  FORMAT_NOT_SUPPORTED: "The requested PDF format is not supported.",
  WATERMARK_FAILED: "PDF watermarking failed. Please try again.",
  SIGNING_FAILED: "PDF signing failed. Please try again.",
  ACCESS_DENIED: "You do not have permission to access this PDF.",
  CACHE_FAILED: "PDF caching failed. Please try again.",
  EXPORT_FAILED: "PDF export failed. Please try again.",
  HTML_NOT_ALLOWED: "HTML content is not allowed in PDFs.",
  TIMEOUT: "PDF generation timed out. Please try again.",
  INVALID_CONTENT: "Invalid content for PDF generation.",
  PDF_SERVICE_ERROR: "PDF service error occurred. Please try again.",
} as const;

export type PdfErrorCode =
  | "PDF_GENERATION_FAILED"
  | "PDF_PREVIEW_FAILED"
  | "PDF_DOWNLOAD_FAILED"
  | "PDF_SIZE_LIMIT"
  | "PDF_PAGE_LIMIT"
  | "PDF_CONVERSION_FAILED"
  | "PDF_SERVICE_UNAVAILABLE"
  | "PDF_AUTH_REQUIRED"
  | "PDF_RATE_LIMIT"
  | "PDF_FORMAT_NOT_SUPPORTED"
  | "PDF_WATERMARK_FAILED"
  | "PDF_SIGNING_FAILED"
  | "PDF_ACCESS_DENIED"
  | "PDF_CACHE_FAILED"
  | "PDF_EXPORT_FAILED"
  | "PDF_HTML_NOT_ALLOWED"
  | "PDF_TIMEOUT"
  | "PDF_INVALID_CONTENT"
  | "PDF_SERVICE_ERROR";

/**
 * Sanitize error message for user display
 * Removes technical details like stack traces, file paths, and internal error codes
 * @param error The error to sanitize
 * @returns A user-friendly error message
 */
export function sanitizeErrorForUser(error: unknown): string {
  if (typeof error === "string") {
    return parseBackendErrorText(error) ?? messageForHttpStatus(500);
  }
  if (error instanceof Error) {
  const message = error.message
      .replace(/Traceback \(most recent call last\):[\s\S]*/g, "")
      .replace(/File "[^"]+", line \d+/g, "")
      .replace(/at [^(]+\([^)]+\)/g, "")
      .replace(/[\x00-\x1F\x7F]/g, "")
      .trim();

    if (message && isSafeUserFacingMessage(message)) {
      return message;
    }
    return messageForHttpStatus(500);
  }

  return messageForHttpStatus(500);
}

/**
 * Create a user-friendly error response
 * Returns a NextResponse with user-friendly message but includes technical details in headers
 * @param message The error message to display to user
 * @param status HTTP status code
 * @param details Technical details for logging (not shown to user)
 * @param requestId Optional request ID for tracking
 * @returns A NextResponse with user-friendly message
 */
export function createUserFriendlyErrorResponse(
  message: string,
  status: number = 500,
  details: string = "",
  requestId?: string
): NextResponse {
  // Generate a request ID if not provided
  const requestIdValue = requestId || `req_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 8)}`;
  
  // Create response with user-friendly message
  const headers = new Headers();
  headers.set("Content-Type", "application/json");
  headers.set("X-Request-ID", requestIdValue);
  
  // Include technical details in headers for developers (not shown to users)
  if (details) {
    headers.set("X-Error-Details", details.slice(0, 500));
  }
  
  const displayMessage =
    message.trim() && isSafeUserFacingMessage(message)
      ? message.trim()
      : messageForHttpStatus(status);

  return NextResponse.json(
    {
      success: false,
      message: displayMessage,
      error_code: status >= 500 ? "SERVER_ERROR" : status >= 400 ? "CLIENT_ERROR" : "UNKNOWN_ERROR",
    },
    {
      status,
      headers,
    }
  );
}

/**
 * Log error details for debugging purposes
 * This function should be called with the full error details for server-side logging
 * @param error The error to log
 * @param context Optional context description (e.g., "GET /api/conversations")
 */
export function logErrorForDebugging(error: unknown, context: string = "Error"): void {
  // Log full error details for developers
  console.error(`[ERROR] ${context}:`, error);
  
  // If it's an Error object, log stack trace in development
  if (IS_DEVELOPMENT && error instanceof Error) {
    console.error("[ERROR] Stack trace:", error.stack);
  }
}

/**
 * Extract error details from a response for debugging
 * This allows developers to access the full error details that are hidden from users
 * @param response The response to extract error details from
 * @returns An object containing error details or null if no details available
 */
export function extractErrorDetailsFromResponse(response: Response): {
  requestId?: string;
  errorDetails?: string;
  userMessage?: string;
  fullResponse?: any;
} | null {
  if (!response.ok) {
    const requestId = response.headers.get("X-Request-ID");
    const errorDetails = response.headers.get("X-Error-Details");
    
    // Try to parse the response body
    let fullResponse: any = null;
    try {
      const clone = response.clone();
      fullResponse = clone.json().catch(() => null);
    } catch {
      // Ignore parsing errors
    }
    
    return {
      requestId,
      errorDetails,
      userMessage: response.statusText,
      fullResponse: fullResponse instanceof Promise ? null : fullResponse
    };
  }
  return null;
}

/**
 * Log error details from a response for debugging
 * This is a convenience function that combines extractErrorDetailsFromResponse with logErrorForDebugging
 * @param response The response with error details
 * @param context Optional context description
 */
export function logResponseErrorForDebugging(response: Response, context: string = "API Error"): void {
  const details = extractErrorDetailsFromResponse(response);
  if (details) {
    const logContext = `[${context}] Request ID: ${details.requestId || 'N/A'}`;
    console.error(logContext, {
      errorDetails: details.errorDetails,
      userMessage: details.userMessage,
      fullResponse: details.fullResponse
    });
  }
}

/**
 * Format error for user display
 * @param error The error to format
 * @returns A user-friendly error message
 */
export function formatErrorForUser(error: unknown): string {
  if (error instanceof Error) {
    // Check for known error patterns and return user-friendly messages
    const message = error.message.toLowerCase();

    if (message.includes("timeout")) {
      return "The request timed out. Please try again.";
    }
    if (message.includes("network") || message.includes("fetch")) {
      return "Unable to connect to the server. Please check your connection and try again.";
    }
    if (message.includes("unauthorized") || message.includes("401")) {
      return "Your session has expired. Please log in again.";
    }
    if (message.includes("forbidden") || message.includes("403")) {
      return "You do not have permission to perform this action.";
    }
    if (message.includes("not found") || message.includes("404")) {
      return "The requested resource was not found.";
    }
    if (message.includes("too many") || message.includes("429")) {
      return "Too many requests. Please wait a moment and try again.";
    }

    const original = error.message.trim();
    if (original && isSafeUserFacingMessage(original)) {
      return original;
    }

    // Client-side PDF export/generation only — not file uploads mentioning ".pdf"
    const isPdfExportError =
      message.includes("jspdf") ||
      message.includes("javascript") ||
      message.includes("pdf generation") ||
      message.includes("pdf export") ||
      message.includes("pdf preview") ||
      message.includes("pdf download");

    if (isPdfExportError) {
      if (message.includes("size") || message.includes("limit")) {
        return PDF_ERROR_MESSAGES.SIZE_LIMIT;
      }
      if (message.includes("page") || message.includes("pages")) {
        return PDF_ERROR_MESSAGES.PAGE_LIMIT;
      }
      if (message.includes("watermark")) {
        return PDF_ERROR_MESSAGES.WATERMARK_FAILED;
      }
      if (message.includes("sign") || message.includes("signature")) {
        return PDF_ERROR_MESSAGES.SIGNING_FAILED;
      }
      if (message.includes("access") || message.includes("permission")) {
        return PDF_ERROR_MESSAGES.ACCESS_DENIED;
      }
      if (message.includes("cache")) {
        return PDF_ERROR_MESSAGES.CACHE_FAILED;
      }
      if (message.includes("export")) {
        return PDF_ERROR_MESSAGES.EXPORT_FAILED;
      }
      if (message.includes("html") || message.includes("content")) {
        return PDF_ERROR_MESSAGES.HTML_NOT_ALLOWED;
      }
      if (message.includes("invalid") || message.includes("format")) {
        return PDF_ERROR_MESSAGES.INVALID_CONTENT;
      }
      return PDF_ERROR_MESSAGES.PDF_SERVICE_ERROR;
    }

    return "Something went wrong. Please try again.";
  }

  return "Something went wrong. Please try again.";
}

/**
 * Create a PDF-specific error response
 * Returns a NextResponse with user-friendly PDF error message
 * @param errorCode The PDF error code
 * @param status HTTP status code
 * @param details Technical details for logging (not shown to user)
 * @param requestId Optional request ID for tracking
 * @returns A NextResponse with user-friendly PDF error message
 */
export function createPdfErrorResponse(
  errorCode: PdfErrorCode,
  status: number = 500,
  details: string = "",
  requestId?: string
): NextResponse {
  // Generate a request ID if not provided
  const requestIdValue = requestId || `req_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 8)}`;

  // Create response with user-friendly message
  const headers = new Headers();
  headers.set("Content-Type", "application/json");
  headers.set("X-Request-ID", requestIdValue);
  headers.set("X-Error-Type", "PDF_ERROR");

  // Include technical details in headers for developers (not shown to users)
  if (details) {
    headers.set("X-Error-Details", details.slice(0, 500));
  }

  // Map error code to user-friendly message
  const errorMessage = PDF_ERROR_MESSAGES[errorCode as keyof typeof PDF_ERROR_MESSAGES] || USER_FRIENDLY_ERROR_MESSAGE;

  return NextResponse.json(
    {
      success: false,
      message: errorMessage,
      error_code: errorCode,
    },
    {
      status,
      headers,
    }
  );
}

/**
 * Sanitize PDF error message for user display
 * Removes technical details specific to PDF generation errors
 * @param error The error to sanitize
 * @returns A user-friendly PDF error message
 */
export function sanitizePdfErrorForUser(error: unknown): string {
  if (error instanceof Error) {
    // Remove PDF-specific technical details
    const message = error.message
      .replace(/jsPDF error: [^\n]+/g, "")
      .replace(/PDF generation failed: [^\n]+/g, "")
      .replace(/PDF service error: [^\n]+/g, "")
      .replace(/PDF conversion failed: [^\n]+/g, "")
      .replace(/PDF [^\s]+ error/g, "")
      .replace(/at [^(]+\([^)]+\)/g, "")
      .replace(/[\x00-\x1F\x7F]/g, "") // Remove control characters
      .trim();

    // Return sanitized message or default PDF error message
    return message || PDF_ERROR_MESSAGES.PDF_SERVICE_ERROR;
  }

  return PDF_ERROR_MESSAGES.PDF_SERVICE_ERROR;
}

/**
 * Log PDF error details for debugging purposes
 * This function should be called with the full PDF error details for server-side logging
 * @param error The error to log
 * @param context Optional context description (e.g., "PDF Generation")
 */
export function logPdfErrorForDebugging(error: unknown, context: string = "PDF Error"): void {
  // Log full error details for developers
  console.error(`[PDF ERROR] ${context}:`, error);

  // If it's an Error object, log stack trace in development
  if (IS_DEVELOPMENT && error instanceof Error) {
    console.error("[PDF ERROR] Stack trace:", error.stack);
  }
}

/**
 * Extract PDF error details from a response for debugging
 * This allows developers to access the full PDF error details that are hidden from users
 * @param response The response to extract error details from
 * @returns An object containing PDF error details or null if no details available
 */
export function extractPdfErrorDetailsFromResponse(response: Response): {
  requestId?: string;
  errorDetails?: string;
  errorCode?: string;
  userMessage?: string;
  fullResponse?: any;
} | null {
  if (!response.ok) {
    const requestId = response.headers.get("X-Request-ID");
    const errorDetails = response.headers.get("X-Error-Details");
    const errorCode = response.headers.get("X-Error-Type");

    // Try to parse the response body
    let fullResponse: any = null;
    try {
      const clone = response.clone();
      fullResponse = clone.json().catch(() => null);
    } catch {
      // Ignore parsing errors
    }

    return {
      requestId,
      errorDetails,
      errorCode,
      userMessage: response.statusText,
      fullResponse: fullResponse instanceof Promise ? null : fullResponse
    };
  }
  return null;
}

/**
 * Log PDF error details from a response for debugging
 * This is a convenience function that combines extractPdfErrorDetailsFromResponse with logPdfErrorForDebugging
 * @param response The response with PDF error details
 * @param context Optional context description
 */
export function logPdfResponseErrorForDebugging(response: Response, context: string = "PDF API Error"): void {
  const details = extractPdfErrorDetailsFromResponse(response);
  if (details) {
    const logContext = `[${context}] Request ID: ${details.requestId || 'N/A'} | Error Code: ${details.errorCode || 'N/A'}`;
    console.error(logContext, {
      errorDetails: details.errorDetails,
      userMessage: details.userMessage,
      fullResponse: details.fullResponse
    });
  }
}

/**
 * Check if an error is a PDF-related error
 * @param error The error to check
 * @returns True if the error is PDF-related
 */
export function isPdfError(error: unknown): boolean {
  if (error instanceof Error) {
    const message = error.message.toLowerCase();
    return message.includes("pdf") ||
           message.includes("javascript") ||
           message.includes("jsPDF") ||
           message.includes("pdf generation") ||
           message.includes("pdf conversion") ||
           message.includes("pdf service");
  }
  return false;
}

/**
 * Get user-friendly message for PDF error
 * @param error The PDF error
 * @returns A user-friendly PDF error message
 */
export function getPdfErrorMessage(error: unknown): string {
  if (isPdfError(error)) {
    if (error instanceof Error) {
      const message = error.message.toLowerCase();

      if (message.includes("size") || message.includes("limit")) {
        return PDF_ERROR_MESSAGES.SIZE_LIMIT;
      }
      if (message.includes("page") || message.includes("pages")) {
        return PDF_ERROR_MESSAGES.PAGE_LIMIT;
      }
      if (message.includes("watermark")) {
        return PDF_ERROR_MESSAGES.WATERMARK_FAILED;
      }
      if (message.includes("sign") || message.includes("signature")) {
        return PDF_ERROR_MESSAGES.SIGNING_FAILED;
      }
      if (message.includes("access") || message.includes("permission")) {
        return PDF_ERROR_MESSAGES.ACCESS_DENIED;
      }
      if (message.includes("cache")) {
        return PDF_ERROR_MESSAGES.CACHE_FAILED;
      }
      if (message.includes("export")) {
        return PDF_ERROR_MESSAGES.EXPORT_FAILED;
      }
      if (message.includes("html") || message.includes("content")) {
        return PDF_ERROR_MESSAGES.HTML_NOT_ALLOWED;
      }
      if (message.includes("timeout")) {
        return PDF_ERROR_MESSAGES.TIMEOUT;
      }
      if (message.includes("invalid") || message.includes("format")) {
        return PDF_ERROR_MESSAGES.INVALID_CONTENT;
      }
      if (message.includes("unauthorized") || message.includes("401")) {
        return PDF_ERROR_MESSAGES.AUTH_REQUIRED;
      }
      if (message.includes("forbidden") || message.includes("403")) {
        return PDF_ERROR_MESSAGES.ACCESS_DENIED;
      }
      if (message.includes("too many") || message.includes("429")) {
        return PDF_ERROR_MESSAGES.RATE_LIMIT;
      }
      if (message.includes("not found") || message.includes("404")) {
        return PDF_ERROR_MESSAGES.SERVICE_UNAVAILABLE;
      }
    }
    return PDF_ERROR_MESSAGES.PDF_SERVICE_ERROR;
  }
  return USER_FRIENDLY_ERROR_MESSAGE;
}

/**
 * Create a PDF error with specific error code
 * @param errorCode The PDF error code
 * @param message Optional custom error message
 * @param details Optional technical details
 * @returns An Error object with PDF error information
 */
export function createPdfError(
  errorCode: PdfErrorCode,
  message?: string,
  details?: string
): Error {
  const errorMessage = message || PDF_ERROR_MESSAGES[errorCode as keyof typeof PDF_ERROR_MESSAGES] || USER_FRIENDLY_ERROR_MESSAGE;
  const error = new Error(errorMessage);

  // Add custom properties for PDF error handling
  (error as any).pdfErrorCode = errorCode;
  (error as any).pdfErrorDetails = details;
  (error as any).isPdfError = true;

  return error;
}