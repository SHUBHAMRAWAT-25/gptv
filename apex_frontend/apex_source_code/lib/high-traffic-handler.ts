/**
 * High Traffic Handler
 *
 * This module provides utilities to handle high traffic scenarios gracefully.
 * It includes functions to detect, handle, and respond to high traffic conditions.
 */

import { NextResponse } from 'next/server';

/**
 * High traffic configuration
 */
export interface HighTrafficConfig {
  /**
   * Message to show when service is unavailable due to high traffic
   */
  message: string;

  /**
   * Minimum retry delay in seconds
   */
  minRetryDelay: number;

  /**
   * Maximum retry delay in seconds
   */
  maxRetryDelay: number;

  /**
   * Enable retry logic
   */
  enableRetry: boolean;
}

/**
 * Default high traffic configuration
 */
export const DEFAULT_HIGH_TRAFFIC_CONFIG: HighTrafficConfig = {
  message: 'Service temporarily unavailable. Please try again later.',
  minRetryDelay: 5,
  maxRetryDelay: 60,
  enableRetry: true
};

/**
 * Detect if a response indicates high traffic
 */
export function isHighTrafficResponse(response: Response): boolean {
  const status = response.status;
  const contentType = response.headers.get('content-type') || '';

  // Check status codes that might indicate high traffic
  if (status === 503 || status === 429 || status === 502) {
    return true;
  }

  // Check if response body contains high traffic message
  if (contentType.includes('application/json')) {
    try {
      const json = JSON.parse(response.statusText || '{}');
      if (json.message && json.message.includes('high traffic')) {
        return true;
      }
    } catch (e) {
      // Not JSON, continue checking
    }
  }

  return false;
}

/**
 * Create a high traffic response
 */
export function createHighTrafficResponse(
  config: HighTrafficConfig = DEFAULT_HIGH_TRAFFIC_CONFIG
): NextResponse {
  const retryAfter = Math.floor(Math.random() * (config.maxRetryDelay - config.minRetryDelay + 1)) + config.minRetryDelay;

  return NextResponse.json(
    {
      success: false,
      message: config.message,
      retryAfter,
      retryEnabled: config.enableRetry
    },
    {
      status: 503,
      headers: {
        'Retry-After': retryAfter.toString(),
        'X-High-Traffic': 'true'
      }
    }
  );
}

/**
 * Handle high traffic scenario with exponential backoff
 */
export async function handleHighTrafficWithBackoff<T>(
  operation: () => Promise<T>,
  config: HighTrafficConfig = DEFAULT_HIGH_TRAFFIC_CONFIG,
  maxAttempts: number = 3
): Promise<T> {
  let attempt = 0;
  let lastError: Error | null = null;

  while (attempt < maxAttempts) {
    try {
      attempt++;
      return await operation();
    } catch (error) {
      lastError = error as Error;
      const response = error as Response;

      // Check if it's a high traffic error
      if (isHighTrafficResponse(response)) {
        if (attempt >= maxAttempts) {
          throw new Error(config.message);
        }

        // Calculate exponential backoff with jitter
        const baseDelay = Math.pow(2, attempt) * 1000; // 2^attempt seconds
        const jitter = Math.random() * 1000; // Add up to 1 second of jitter
        const delay = Math.min(baseDelay + jitter, config.maxRetryDelay * 1000);

        console.log(`[High Traffic] Attempt ${attempt} failed. Retrying in ${delay}ms...`);

        // Wait before retrying
        await new Promise<void>((resolve) => setTimeout(resolve, delay));
      } else {
        // Not a high traffic error, rethrow
        throw error;
      }
    }
  }

  throw new Error(config.message);
}

/**
 * Check if content contains high traffic message
 */
export function containsHighTrafficMessage(content: string): boolean {
  if (!content || typeof content !== 'string') {
    return false;
  }

  const highTrafficMessages = [
    'We are currently experiencing high traffic',
    'high traffic',
    'service busy',
    'too many requests',
    'service temporarily unavailable',
    'chat service is currently busy'
  ];

  return highTrafficMessages.some(message =>
    content.toLowerCase().includes(message.toLowerCase())
  );
}

/**
 * Strip high traffic message from content
 */
export function stripHighTrafficMessage(content: string): string {
  if (!content || typeof content !== 'string') {
    return content;
  }

  const highTrafficSuffixes = [
    "\n\n[We are currently experiencing high traffic. Please try again shortly.]",
    "\n\nWe are currently experiencing high traffic. Please try again shortly.",
    "\n\n[Service temporarily unavailable. Please try again later.]",
    "\n\n[Chat service is currently busy. Please try again shortly.]"
  ];

  // Check for exact suffix matches
  for (const suffix of highTrafficSuffixes) {
    if (content.endsWith(suffix)) {
      const stripped = content.slice(0, -suffix.length);
      return stripped.trim().length > 0 ? stripped : content;
    }
  }

  // Check if content contains high traffic message in the middle
  if (containsHighTrafficMessage(content)) {
    // Try to extract the meaningful part before the error message
    const parts = content.split(/\n\[/);
    if (parts.length > 1 && parts[0].trim().length > 0) {
      return parts[0].trim();
    }
  }

  return content;
}

/**
 * Get retry delay for high traffic scenario
 */
export function getRetryDelay(
  attempt: number,
  config: HighTrafficConfig = DEFAULT_HIGH_TRAFFIC_CONFIG
): number {
  // Exponential backoff with jitter
  const baseDelay = Math.pow(2, attempt) * 1000;
  const jitter = Math.random() * 1000;
  return Math.min(baseDelay + jitter, config.maxRetryDelay * 1000);
}