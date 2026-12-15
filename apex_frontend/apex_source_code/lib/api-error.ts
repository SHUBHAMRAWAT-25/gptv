/**
 * API error normalization layer.
 *
 * Problem this solves:
 *   Raw fetch errors and backend HTTP error responses have wildly different shapes.
 *   Letting them propagate raw means: (a) components have to handle many formats,
 *   (b) internal details (stack traces, error codes) may reach the user.
 *
 * What this provides:
 *   - `ApiError` — a typed error class with errorCode, status, and safe user message.
 *   - `normalizeApiError` — converts any fetch Response or thrown Error into ApiError.
 *   - `isApiError` — type guard.
 *   - `safeErrorMessage` — always returns a safe, user-friendly string.
 *
 * Rules:
 *   - NEVER expose raw `error.message` directly to users in production.
 *   - NEVER expose HTTP status codes or stack traces to users.
 *   - `ApiError.message` is always safe to display.
 */

// Add to imports
import { ErrorCodes, type ErrorCode, getDisplayCode, getInternalCode } from './error-codes';

// TypeScript type definitions
type TypeError = Error;
type DOMException = Error;

export class ApiError extends Error {
  readonly errorCode: ErrorCode;
  readonly displayCode: number;
  readonly status: number;
  readonly requestId: string | null;

  constructor(
    message: string,
    errorCode: ErrorCode = ErrorCodes.LLM_500_INTERNAL_ERROR.code as ErrorCode,
    status: number = 500,
    requestId: string | null = null
  ) {
    super(message);
    this.name = "ApiError";
    this.errorCode = errorCode;
    this.displayCode = getDisplayCode(errorCode);
    this.status = status;
    this.requestId = requestId;
  }
}

export function isApiError(error: unknown): error is ApiError {
  return error instanceof ApiError;
}

/**
 * Extract a structured error from a non-OK fetch Response.
 * Tries to parse the backend's structured error format first, then falls back
 * to safe generic messages.
 */
export async function normalizeApiError(response: Response): Promise<ApiError> {
  const requestId = response.headers.get("x-request-id");
  let errorCode: ErrorCode = ErrorCodes.HTTP_ERROR.code as ErrorCode;
  let message = _genericMessageForStatus(response.status);

  try {
    const contentType = response.headers.get("content-type") ?? "";
    if (contentType.includes("application/json")) {
      const body = await response.json() as Record<string, unknown>;
      // Backend structured error format: { success: false, error_code, message }
      if (typeof body.error_code === "string") {
        // Map backend error codes to our standardized codes
        const backendCode = body.error_code;
        if (backendCode.includes("LLM") || backendCode.includes("500")) {
          errorCode = ErrorCodes.LLM_500_INTERNAL_ERROR.code as ErrorCode;
        } else if (backendCode.includes("UI") || backendCode.includes("400")) {
          errorCode = ErrorCodes.UI_400_FEATURE_DISABLED.code as ErrorCode;
        } else if (backendCode.includes("401")) {
          errorCode = ErrorCodes.API_401_UNAUTHORIZED.code as ErrorCode;
        } else if (backendCode.includes("403")) {
          errorCode = ErrorCodes.API_403_FORBIDDEN.code as ErrorCode;
        } else if (backendCode.includes("404")) {
          errorCode = ErrorCodes.API_404_NOT_FOUND.code as ErrorCode;
        } else if (backendCode.includes("429")) {
          errorCode = ErrorCodes.API_429_RATE_LIMIT.code as ErrorCode;
        } else {
          errorCode = ErrorCodes.HTTP_ERROR.code as ErrorCode;
        }
      }
      if (typeof body.message === "string" && body.message.length < 500) {
        if (
          !body.message.includes("Traceback") &&
          !body.message.includes("File \"")
        ) {
          message = body.message;
        }
      } else if (typeof body.detail === "string" && body.detail.length < 500) {
        if (
          !body.detail.includes("Traceback") &&
          !body.detail.includes("File \"")
        ) {
          message = body.detail;
        }
      } else if (Array.isArray(body.detail)) {
        const parts = body.detail
          .map((err: unknown) =>
            err && typeof err === "object" && "msg" in err
              ? String((err as { msg: unknown }).msg)
              : ""
          )
          .filter((m: string) => m);
        if (parts.length) message = parts.join(", ");
      }
    }
  } catch {
    // JSON parse failed — use the generic message already set
  }

  return new ApiError(message, errorCode, response.status, requestId);
}

/**
 * Convert any thrown value into an ApiError.
 * Useful in catch blocks where you don't know the error shape.
 */
export function toApiError(error: unknown): ApiError {
  if (isApiError(error)) return error;

  if (error instanceof TypeError && error.message.toLowerCase().includes("fetch")) {
    return new ApiError(
      "Unable to connect to the server. Please check your connection and try again.",
      ErrorCodes.NETWORK_ERROR.code as ErrorCode,
      0
    );
  }

  if (error instanceof DOMException && error.name === "AbortError") {
    return new ApiError(
      "The request timed out. Please try again.",
      ErrorCodes.REQUEST_TIMEOUT.code as ErrorCode,
      0
    );
  }

  // PDF-specific error handling
  if (error instanceof Error) {
    const message = error.message.toLowerCase();

    if (message.includes("pdf") && message.includes("generation")) {
      return new ApiError(
        "PDF generation failed. Please try again or contact support if the problem persists.",
        ErrorCodes.PDF_GENERATION_ERROR.code as ErrorCode,
        500
      );
    }

    if (message.includes("pdf") && message.includes("download")) {
      return new ApiError(
        "PDF download failed. Please try again.",
        ErrorCodes.PDF_DOWNLOAD_ERROR.code as ErrorCode,
        500
      );
    }

    if (message.includes("pdf") && message.includes("preview")) {
      return new ApiError(
        "PDF preview failed. Please try again.",
        ErrorCodes.PDF_PREVIEW_ERROR.code as ErrorCode,
        500
      );
    }

    if (message.includes("pdf") && message.includes("service")) {
      return new ApiError(
        "PDF service is unavailable. Please try again later.",
        ErrorCodes.PDF_SERVICE_UNAVAILABLE.code as ErrorCode,
        503
      );
    }

    if (message.includes("pdf") && message.includes("format")) {
      return new ApiError(
        "Invalid PDF format. Please check your input and try again.",
        ErrorCodes.PDF_FORMAT_ERROR.code as ErrorCode,
        400
      );
    }

    if (message.includes("pdf") && message.includes("content") && message.includes("empty")) {
      return new ApiError(
        "PDF content cannot be empty. Please provide content to generate the PDF.",
        ErrorCodes.PDF_EMPTY_CONTENT_ERROR.code as ErrorCode,
        400
      );
    }

    if (message.includes("pdf") && message.includes("size")) {
      return new ApiError(
        "PDF file size exceeds the limit. Please reduce the content size.",
        ErrorCodes.PDF_SIZE_LIMIT_ERROR.code as ErrorCode,
        400
      );
    }
  }

  // Unknown error — use generic message, never expose `error.message` raw
  return new ApiError(
    "An unexpected error occurred. Please try again.",
    ErrorCodes.UNKNOWN_ERROR.code as ErrorCode,
    500
  );
}

/**
 * Always returns a safe, user-friendly string from any error type.
 * Use this as the last resort before rendering an error message.
 */
export function safeErrorMessage(error: unknown): string {
  if (isApiError(error)) return error.message;
  if (error instanceof Error) return error.message;
  return "An unexpected error occurred. Please try again.";
}

/**
 * Map HTTP status codes to generic user-facing messages.
 * These are displayed when the backend doesn't return a structured message.
 */
function _genericMessageForStatus(status: number): string {
  if (status === 401) return "Your session has expired. Please log in again.";
  if (status === 403) return "You do not have permission to perform this action.";
  if (status === 404) return "The requested resource was not found.";
  if (status === 429) return "Too many requests. Please wait a moment and try again.";
  if (status >= 500) return "The server encountered an error. Please try again.";
  if (status >= 400) return "The request could not be processed. Please check your input.";
  return "An unexpected error occurred. Please try again.";
}

/**
 * PDF-specific error codes for easier error handling
 */
export const PdfErrorCodes = {
  PDF_GENERATION_ERROR: "PDF_GENERATION_ERROR",
  PDF_DOWNLOAD_ERROR: "PDF_DOWNLOAD_ERROR",
  PDF_PREVIEW_ERROR: "PDF_PREVIEW_ERROR",
  PDF_SERVICE_UNAVAILABLE: "PDF_SERVICE_UNAVAILABLE",
  PDF_FORMAT_ERROR: "PDF_FORMAT_ERROR",
  PDF_EMPTY_CONTENT_ERROR: "PDF_EMPTY_CONTENT_ERROR",
  PDF_SIZE_LIMIT_ERROR: "PDF_SIZE_LIMIT_ERROR",
  PDF_CONVERSION_ERROR: "PDF_CONVERSION_ERROR",
  PDF_RENDERING_ERROR: "PDF_RENDERING_ERROR",
  PDF_AUTHENTICATION_ERROR: "PDF_AUTHENTICATION_ERROR",
} as const;

/**
 * Check if an error is PDF-related
 *
 * @param error - The error to check
 * @returns true if the error is PDF-related, false otherwise
 */
export function isPdfError(error: unknown): boolean {
  if (isApiError(error)) {
    const pdfCodes = Object.values(PdfErrorCodes) as string[];
    return pdfCodes.includes(error.errorCode as string);
  }

  if (error instanceof Error) {
    const message = error.message.toLowerCase();
    return message.includes("pdf");
  }

  return false;
}

/**
 * Get PDF-specific error message
 *
 * @param error - The error to get message from
 * @returns User-friendly PDF error message
 */
export function getPdfErrorMessage(error: unknown): string {
  if (isApiError(error)) {
    const errorCode = error.errorCode;

    switch (errorCode) {
      case PdfErrorCodes.PDF_GENERATION_ERROR:
        return "PDF generation failed. Please try again or contact support if the problem persists.";
      case PdfErrorCodes.PDF_DOWNLOAD_ERROR:
        return "PDF download failed. Please try again.";
      case PdfErrorCodes.PDF_PREVIEW_ERROR:
        return "PDF preview failed. Please try again.";
      case PdfErrorCodes.PDF_SERVICE_UNAVAILABLE:
        return "PDF service is unavailable. Please try again later.";
      case PdfErrorCodes.PDF_FORMAT_ERROR:
        return "Invalid PDF format. Please check your input and try again.";
      case PdfErrorCodes.PDF_EMPTY_CONTENT_ERROR:
        return "PDF content cannot be empty. Please provide content to generate the PDF.";
      case PdfErrorCodes.PDF_SIZE_LIMIT_ERROR:
        return "PDF file size exceeds the limit. Please reduce the content size.";
      case PdfErrorCodes.PDF_CONVERSION_ERROR:
        return "PDF conversion failed. Please try a different format.";
      case PdfErrorCodes.PDF_RENDERING_ERROR:
        return "PDF rendering failed. Please try again.";
      case PdfErrorCodes.PDF_AUTHENTICATION_ERROR:
        return "PDF service authentication failed. Please log in again.";
      default:
        return error.message;
    }
  }

  if (error instanceof Error) {
    const message = error.message.toLowerCase();

    if (message.includes("pdf") && message.includes("generation")) {
      return "PDF generation failed. Please try again or contact support if the problem persists.";
    }

    if (message.includes("pdf") && message.includes("download")) {
      return "PDF download failed. Please try again.";
    }

    if (message.includes("pdf") && message.includes("preview")) {
      return "PDF preview failed. Please try again.";
    }

    if (message.includes("pdf") && message.includes("service")) {
      return "PDF service is unavailable. Please try again later.";
    }

    if (message.includes("pdf") && message.includes("format")) {
      return "Invalid PDF format. Please check your input and try again.";
    }

    if (message.includes("pdf") && message.includes("content") && message.includes("empty")) {
      return "PDF content cannot be empty. Please provide content to generate the PDF.";
    }

    if (message.includes("pdf") && message.includes("size")) {
      return "PDF file size exceeds the limit. Please reduce the content size.";
    }
  }

  return "An unexpected PDF error occurred. Please try again.";
}

/**
 * Create a PDF-specific ApiError
 *
 * @param message - Error message
 * @param errorCode - PDF error code
 * @param status - HTTP status code
 * @param requestId - Optional request ID
 * @returns ApiError with PDF-specific error code
 */
export function createPdfError(
  message: string,
  errorCode: keyof typeof PdfErrorCodes,
  status: number = 500,
  requestId: string | null = null
): ApiError {
  // Map PDF error codes to our standardized codes
  const mappedCode: ErrorCode = ErrorCodes[errorCode as keyof typeof ErrorCodes].code as ErrorCode;
  return new ApiError(
    message,
    mappedCode,
    status,
    requestId
  );
}
