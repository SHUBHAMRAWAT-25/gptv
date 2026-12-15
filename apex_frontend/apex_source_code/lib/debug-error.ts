/**
 * Developer utility for debugging errors in the application.
 * 
 * This module provides utilities to help developers debug errors by:
 * - Logging error details to the console with proper formatting
 * - Extracting error details from API responses
 * - Displaying request IDs for tracking errors across logs
 * 
 * Usage in development:
 *   import { debugError } from '@/lib/debug-error';
 *   
 *   // Log an error with context
 *   debugError(error, 'Failed to load conversations');
 *   
 *   // Log an API response error
 *   if (!response.ok) {
 *     debugError(response, 'API response error');
 *   }
 */

import { extractErrorDetailsFromResponse, logErrorForDebugging } from './error-handler';

/**
 * Debug an error with context
 * Logs the error with proper formatting and context for developers
 * @param error The error to debug (can be an Error object, Response, or unknown)
 * @param context Optional context description (e.g., "Failed to load conversations")
 * @param requestId Optional request ID for tracking
 */
export function debugError(
  error: unknown,
  context: string = "Error",
  requestId?: string
): void {
  // Check if it's a Response object
  if (error instanceof Response) {
    const details = extractErrorDetailsFromResponse(error);
    if (details) {
      const logContext = `[${context}] Request ID: ${details.requestId || requestId || 'N/A'}`;
      console.error(logContext, {
        errorDetails: details.errorDetails,
        userMessage: details.userMessage,
        fullResponse: details.fullResponse,
        status: error.status,
        statusText: error.statusText
      });
    } else {
      console.log(`[${context}] Response was successful (no error to debug)`);
    }
    return;
  }

  // Check if it's an Error object
  if (error instanceof Error) {
    const logContext = `[${context}] Request ID: ${requestId || 'N/A'}`;
    console.error(logContext, {
      message: error.message,
      stack: error.stack,
      name: error.name
    });
    return;
  }

  // For other types of errors
  const logContext = `[${context}] Request ID: ${requestId || 'N/A'}`;
  console.error(logContext, error);
}

/**
 * Debug an error and log it for debugging purposes
 * This combines debugError with logErrorForDebugging for comprehensive logging
 * @param error The error to debug
 * @param context Optional context description
 */
export function debugAndLogError(
  error: unknown,
  context: string = "Error"
): void {
  debugError(error, context);
  logErrorForDebugging(error, context);
}

/**
 * Extract and format error details from a response
 * This is useful for displaying error details in development tools or console
 * @param response The response to extract error details from
 * @returns A formatted string with error details
 */
export function getErrorDetailsFromResponse(response: Response): string {
  const details = extractErrorDetailsFromResponse(response);
  if (!details) {
    return "No error details available (response was successful)";
  }

  const lines: string[] = [];
  lines.push(`=== Error Details ===`);
  lines.push(`Status: ${response.status} ${response.statusText}`);
  lines.push(`Request ID: ${details.requestId || 'N/A'}`);
  
  if (details.errorDetails) {
    lines.push(`Error Details: ${details.errorDetails}`);
  }
  
  if (details.fullResponse) {
    lines.push(`Full Response: ${JSON.stringify(details.fullResponse, null, 2)}`);
  }
  
  lines.push(`====================`);
  
  return lines.join('\n');
}

/**
 * Check if the current environment is development
 * This can be used to conditionally enable debug features
 */
export const IS_DEVELOPMENT = process.env.NODE_ENV === "development";

/**
 * Log a warning in development mode only
 * @param message The warning message
 * @param details Optional additional details
 */
export function devWarning(message: string, details?: unknown): void {
  if (IS_DEVELOPMENT) {
    console.warn(`[DEV WARNING] ${message}`, details || '');
  }
}

/**
 * Log a message in development mode only
 * @param message The message to log
 * @param details Optional additional details
 */
export function devLog(message: string, details?: unknown): void {
  if (IS_DEVELOPMENT) {
    console.log(`[DEV] ${message}`, details || '');
  }
}