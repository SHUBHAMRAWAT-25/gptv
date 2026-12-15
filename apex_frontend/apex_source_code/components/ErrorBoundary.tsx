"use client";

import React, { Component, ErrorInfo, ReactNode } from "react";

/**
 * Maps backend error codes to user-friendly error messages
 */
const ERROR_MESSAGES: Record<string, { title: string; description: string }> = {
  "INTERNAL_SERVER_ERROR": {
    title: "Service Unavailable",
    description: "We're experiencing technical difficulties. Please try again in a few minutes."
  },
  "REDIS_UNAVAILABLE": {
    title: "Service Unavailable",
    description: "We're unable to save your conversation. Please try again later."
  },
  "SERVER_BUSY": {
    title: "High Traffic",
    description: "We're experiencing high traffic. Please try again shortly."
  },
  "AUTH_INVALID_TOKEN": {
    title: "Authentication Required",
    description: "Your session has expired. Please log in again."
  },
  "USER_NOT_AUTHORIZED": {
    title: "Access Denied",
    description: "You don't have permission to access this resource."
  },
  "ARTIFACT_NOT_FOUND": {
    title: "Resource Not Found",
    description: "The requested resource could not be found or has expired."
  },
  "INVALID_JSON": {
    title: "Invalid Request",
    description: "The request format is invalid. Please try again."
  },
  "VALIDATION_ERROR": {
    title: "Invalid Input",
    description: "Please check your input and try again."
  },
  "EMAIL_SEND_FAILED": {
    title: "Email Service Unavailable",
    description: "We're unable to send emails at the moment. Please try again later."
  },
  "FETCH_ERROR": {
    title: "Connection Error",
    description: "We're unable to connect to the service. Please check your internet connection."
  },
  "NETWORK_ERROR": {
    title: "Network Error",
    description: "Unable to connect to the server. Please check your network connection."
  },
  "TIMEOUT_ERROR": {
    title: "Request Timeout",
    description: "The request took too long to complete. Please try again."
  }
};

interface Props {
  children: ReactNode;
  fallback?: ReactNode;
  onError?: (error: Error, errorInfo: ErrorInfo) => void;
}

interface State {
  hasError: boolean;
  error: Error | null;
  errorId: string | null;
}

/**
 * Global error boundary — catches any render-phase exception in the subtree
 * and shows a recovery UI instead of a blank screen.
 *
 * Usage:
 *   <ErrorBoundary>
 *     <YourComponent />
 *   </ErrorBoundary>
 */
export class ErrorBoundary extends Component<Props, State> {
  constructor(props: Props) {
    super(props);
    this.state = { hasError: false, error: null, errorId: null };
  }

  static getDerivedStateFromError(error: Error): State {
    const errorId = `err_${Date.now().toString(36)}`;
    return { hasError: true, error, errorId };
  }

  componentDidCatch(error: Error, errorInfo: ErrorInfo): void {
    const { onError, } = this.props;
    const { errorId } = this.state;

    // Call custom handler if provided
    onError?.(error, errorInfo);

    // Report to backend log endpoint (fire-and-forget — never blocks render)
    if (typeof window !== "undefined") {
      const payload = {
        message: error.message || "Unknown render error",
        // Never send full stack in production — could leak internals
        stack:
          process.env.NODE_ENV === "development"
            ? error.stack?.slice(0, 2000)
            : undefined,
        url: window.location.href,
        error_id: errorId,
        user_agent: navigator.userAgent.slice(0, 200),
      };
      fetch("/api/log-client-error", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
        keepalive: true,
      }).catch(() => {
        // Silently ignore — we must never throw inside componentDidCatch
      });
    }

    if (process.env.NODE_ENV === "development") {
      console.error("[ErrorBoundary] Caught render error:", error, errorInfo);
    }
  }

  handleReset = (): void => {
    this.setState({ hasError: false, error: null, errorId: null });
  };

  render(): ReactNode {
    if (this.state.hasError) {
      if (this.props.fallback) {
        return this.props.fallback;
      }
      return (
        <DefaultErrorFallback
          errorId={this.state.errorId}
          onReset={this.handleReset}
          error={this.state.error}
        />
      );
    }
    return this.props.children;
  }
}

interface FallbackProps {
  errorId: string | null;
  onReset: () => void;
  error: Error | null;
}

function DefaultErrorFallback({ errorId, onReset, error }: FallbackProps) {
  return (
    <div
      role="alert"
      style={{
        display: "flex",
        flexDirection: "column",
        alignItems: "center",
        justifyContent: "center",
        minHeight: "100vh",
        padding: "2rem",
        textAlign: "center",
        background: "var(--background, #f9fafb)",
        color: "var(--foreground, #111827)",
        fontFamily: "inherit",
      }}
    >
      <div
        style={{
          fontSize: "3rem",
          marginBottom: "1rem",
          lineHeight: 1,
        }}
        aria-hidden="true"
      >
        ⚠️
      </div>
      <h1
        style={{
          fontSize: "1.5rem",
          fontWeight: 700,
          marginBottom: "0.5rem",
        }}
      >
        {error && ERROR_MESSAGES[error.name as keyof typeof ERROR_MESSAGES]
          ? ERROR_MESSAGES[error.name as keyof typeof ERROR_MESSAGES].title
          : "We are experiencing heavy traffic"}
      </h1>
      <p
        style={{
          color: "var(--muted-foreground, #6b7280)",
          marginBottom: "1.5rem",
          maxWidth: "400px",
        }}
      >
        {error && ERROR_MESSAGES[error.name as keyof typeof ERROR_MESSAGES]
          ? ERROR_MESSAGES[error.name as keyof typeof ERROR_MESSAGES].description
          : "Please wait a moment and try again. Our team is working to resolve the issue."}
      </p>
      <div style={{ display: "flex", gap: "0.75rem", flexWrap: "wrap", justifyContent: "center" }}>
        <button
          id="error-boundary-retry-btn"
          onClick={onReset}
          style={{
            padding: "0.625rem 1.5rem",
            borderRadius: "0.5rem",
            border: "none",
            background: "var(--primary, #2563eb)",
            color: "#fff",
            fontWeight: 600,
            cursor: "pointer",
            fontSize: "0.875rem",
          }}
        >
          Try again
        </button>
        <button
          id="error-boundary-reload-btn"
          onClick={() => window.location.reload()}
          style={{
            padding: "0.625rem 1.5rem",
            borderRadius: "0.5rem",
            border: "1px solid var(--border, #d1d5db)",
            background: "transparent",
            color: "inherit",
            fontWeight: 600,
            cursor: "pointer",
            fontSize: "0.875rem",
          }}
        >
          Reload page
        </button>
      </div>
      {errorId && (
        <p
          style={{
            marginTop: "1.5rem",
            fontSize: "0.75rem",
            color: "var(--muted-foreground, #9ca3af)",
          }}
        >
          Error ID: {errorId}
        </p>
      )}
    </div>
  );
}

export default ErrorBoundary;
