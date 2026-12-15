/**
 * Reusable API error fallback component.
 * Used when an API call fails and we need to show the user a friendly message
 * with a retry option.
 *
 * Never shows raw error.message or stack traces to the user.
 */
"use client";

import React from "react";

/**
 * Maps backend error codes to user-friendly error messages
 */
const ERROR_MESSAGES: Record<string, { code: number; title: string; description: string }> = {
  "INTERNAL_SERVER_ERROR": {
    code: 500,
    title: "Service Unavailable",
    description: "We're experiencing technical difficulties. Please try again in a few minutes."
  },
  "REDIS_UNAVAILABLE": {
    code: 503,
    title: "Service Unavailable",
    description: "We're unable to save your conversation. Please try again later."
  },
  "SERVER_BUSY": {
    code: 503,
    title: "High Traffic",
    description: "We're experiencing high traffic. Please try again shortly."
  },
  "AUTH_INVALID_TOKEN": {
    code: 401,
    title: "Authentication Required",
    description: "Your session has expired. Please log in again."
  },
  "USER_NOT_AUTHORIZED": {
    code: 403,
    title: "Access Denied",
    description: "You don't have permission to access this resource."
  },
  "ARTIFACT_NOT_FOUND": {
    code: 404,
    title: "Resource Not Found",
    description: "The requested resource could not be found or has expired."
  },
  "INVALID_JSON": {
    code: 400,
    title: "Invalid Request",
    description: "The request format is invalid. Please try again."
  },
  "VALIDATION_ERROR": {
    code: 422,
    title: "Invalid Input",
    description: "Please check your input and try again."
  },
  "EMAIL_SEND_FAILED": {
    code: 503,
    title: "Email Service Unavailable",
    description: "We're unable to send emails at the moment. Please try again later."
  },
  "FETCH_ERROR": {
    code: 503,
    title: "Connection Error",
    description: "We're unable to connect to the service. Please check your internet connection."
  },
  "NETWORK_ERROR": {
    code: 503,
    title: "Network Error",
    description: "Unable to connect to the server. Please check your network connection."
  },
  "TIMEOUT_ERROR": {
    code: 408,
    title: "Request Timeout",
    description: "The request took too long to complete. Please try again."
  }
};

interface ApiErrorStateProps {
  /** User-friendly description of what failed (e.g. "Loading conversations"). */
  context?: string;
  /** Called when the user clicks Retry — should re-trigger the failed operation. */
  onRetry?: () => void;
  /** Optional error code received from backend (e.g. "REDIS_UNAVAILABLE"). */
  errorCode?: string;
  /** Custom class name for the container. */
  className?: string;
}

export function ApiErrorState({
  context = "This content",
  onRetry,
  errorCode,
  className,
}: ApiErrorStateProps) {
  return (
    <div
      role="alert"
      aria-live="polite"
      className={className}
      style={{
        display: "flex",
        flexDirection: "column",
        alignItems: "center",
        justifyContent: "center",
        padding: "2rem 1rem",
        gap: "0.75rem",
        textAlign: "center",
      }}
    >
      <span
        style={{ fontSize: "2rem", lineHeight: 1 }}
        aria-hidden="true"
      >
        🔌
      </span>
      {errorCode && ERROR_MESSAGES[errorCode] ? (
        <>
          <p
            style={{
              fontWeight: 600,
              fontSize: "0.9375rem",
              color: "var(--foreground, #111827)",
              margin: 0,
            }}
          >
            {ERROR_MESSAGES[errorCode].title}
          </p>
          <p
            style={{
              fontSize: "0.8125rem",
              color: "var(--muted-foreground, #6b7280)",
              margin: 0,
              maxWidth: "280px",
            }}
          >
            {ERROR_MESSAGES[errorCode].description}
          </p>
        </>
      ) : (
        <>
          <p
            style={{
              fontWeight: 600,
              fontSize: "0.9375rem",
              color: "var(--foreground, #111827)",
              margin: 0,
            }}
          >
            Error 500
          </p>
          <p
            style={{
              fontSize: "0.8125rem",
              color: "var(--muted-foreground, #6b7280)",
              margin: 0,
              maxWidth: "280px",
            }}
          >
            Please wait a moment and try again. Our team is working to resolve the issue.
          </p>
        </>
      )}

      {onRetry && (
        <button
          id={`api-error-retry-${errorCode ?? "default"}`}
          onClick={onRetry}
          style={{
            marginTop: "0.25rem",
            padding: "0.5rem 1.25rem",
            borderRadius: "0.5rem",
            border: "1px solid var(--border, #d1d5db)",
            background: "var(--background, #fff)",
            color: "var(--foreground, #111827)",
            fontWeight: 600,
            fontSize: "0.8125rem",
            cursor: "pointer",
            transition: "background 0.15s",
          }}
          onMouseOver={(e) => {
            (e.currentTarget as any).style.background =
              "var(--accent, #f3f4f6)";
          }}
          onMouseOut={(e) => {
            (e.currentTarget as any).style.background =
              "var(--background, #fff)";
          }}
        >
          ↻ Try again
        </button>
      )}

      {errorCode && process.env.NODE_ENV === "development" && (
        <p
          style={{
            fontSize: "0.7rem",
            color: "var(--muted-foreground, #9ca3af)",
            fontFamily: "monospace",
            margin: 0,
          }}
        >
          {errorCode}
        </p>
      )}
    </div>
  );
}

export default ApiErrorState;
