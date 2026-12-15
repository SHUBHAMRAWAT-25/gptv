/**
 * Traffic Control and Rate Limiting Utilities
 *
 * This module provides utilities to manage high traffic scenarios,
 * including rate limiting, queue management, and graceful degradation.
 */

import { NextResponse } from 'next/server';

/**
 * Rate limiting configuration
 */
export interface RateLimitConfig {
  windowMs: number;          // Time window in milliseconds
  maxRequests: number;       // Maximum requests allowed per window
  message?: string;          // Custom rate limit message
  statusCode?: number;       // HTTP status code (default: 429)
}

/**
 * Default rate limiting configuration
 */
export const DEFAULT_RATE_LIMIT: RateLimitConfig = {
  windowMs: 60 * 1000,      // 1 minute
  maxRequests: 100,         // 100 requests per minute
  message: 'Too many requests. Please try again later.',
  statusCode: 429
};

/**
 * In-memory rate limiter using Map
 */
class InMemoryRateLimiter {
  private limits: Map<string, { count: number; resetMs: number }>;
  private config: RateLimitConfig;

  constructor(config: RateLimitConfig = DEFAULT_RATE_LIMIT) {
    this.config = config;
    this.limits = new Map();
  }

  /**
   * Check if a request should be rate limited
   */
  isRateLimited(key: string): boolean {
    // Disabled rate limiting - always return false
    // const now = Date.now();
    // const entry = this.limits.get(key);
    //
    // if (!entry) {
    //   // First request in this window
    //   this.limits.set(key, { count: 1, resetMs: now + this.config.windowMs });
    //   return false;
    // }
    //
    // // Check if window has expired
    // if (now > entry.resetMs) {
    //   this.limits.set(key, { count: 1, resetMs: now + this.config.windowMs });
    //   return false;
    // }
    //
    // // Check if limit exceeded
    // if (entry.count >= this.config.maxRequests) {
    //   return true;
    // }
    //
    // // Increment count
    // entry.count++;
    // this.limits.set(key, entry);
    return false;
  }

  /**
   * Get remaining requests and reset time for a key
   */
  getRateLimitInfo(key: string): { remaining: number; reset: number } | null {
    const now = Date.now();
    const entry = this.limits.get(key);

    if (!entry || now > entry.resetMs) {
      return { remaining: this.config.maxRequests, reset: 0 };
    }

    return {
      remaining: Math.max(0, this.config.maxRequests - entry.count),
      reset: entry.resetMs - now
    };
  }

  /**
   * Clear expired entries (optional cleanup)
   */
  cleanupExpired(): void {
    const now = Date.now();
    for (const [key, entry] of this.limits.entries()) {
      if (now > entry.resetMs) {
        this.limits.delete(key);
      }
    }
  }
}

/**
 * Create a new rate limiter instance
 */
export function createRateLimiter(config?: RateLimitConfig): InMemoryRateLimiter {
  return new InMemoryRateLimiter(config);
}

/**
 * Rate limiter for API routes
 */
export const apiRateLimiter = createRateLimiter({
  windowMs: 15 * 1000,       // 15 seconds
  maxRequests: 50,          // 50 requests per 15 seconds
  message: 'API rate limit exceeded. Please try again later.',
  statusCode: 429
});

/**
 * Rate limiter for chat endpoints
 */
export const chatRateLimiter = createRateLimiter({
  windowMs: 15 * 1000,       // 15 seconds
  maxRequests: 100,         // 100 requests per 15 seconds
  message: 'Chat service is currently busy. Please try again shortly.',
  statusCode: 429
});

/**
 * Create a rate limited response
 */
export function createRateLimitResponse(
  config: RateLimitConfig,
  key: string
): NextResponse {
  const info = apiRateLimiter.getRateLimitInfo(key);

  return NextResponse.json(
    {
      success: false,
      message: config.message || DEFAULT_RATE_LIMIT.message,
      retryAfter: info?.reset || config.windowMs,
      limit: config.maxRequests,
      remaining: info?.remaining || 0
    },
    { status: config.statusCode || DEFAULT_RATE_LIMIT.statusCode }
  );
}

/**
 * Traffic control middleware for API routes
 */
export async function withTrafficControl(
  request: Request,
  handler: () => Promise<Response>,
  rateLimiter: InMemoryRateLimiter = apiRateLimiter
): Promise<Response> {
  // Extract client IP from headers or connection
  const ip = request.headers.get('x-forwarded-for') ||
             request.headers.get('x-real-ip') ||
             request.headers.get('cf-connecting-ip') ||
             'unknown';

  // Check rate limit
  // if (rateLimiter.isRateLimited(ip)) {
  //   return createRateLimitResponse(
  //     DEFAULT_RATE_LIMIT,
  //     ip
  //   );
  // }

  try {
    return await handler();
  } catch (error) {
    // Log the error and return a graceful error response
    console.error('[Traffic Control] Request failed:', error);
    return NextResponse.json(
      {
        success: false,
        message: 'Service temporarily unavailable. Please try again later.'
      },
      { status: 503 }
    );
  }
}

/**
 * Queue-based request processing for high traffic scenarios
 */
export class RequestQueue {
  private queue: Array<() => Promise<void>>;
  private processing: boolean;
  private maxConcurrency: number;
  private currentConcurrency: number;

  constructor(maxConcurrency: number = 5) {
    this.queue = [];
    this.processing = false;
    this.maxConcurrency = maxConcurrency;
    this.currentConcurrency = 0;
  }

  /**
   * Add a request to the queue
   */
  enqueue(request: () => Promise<void>): void {
    this.queue.push(request);

    if (!this.processing) {
      this.processQueue();
    }
  }

  /**
   * Process the queue with concurrency control
   */
  private async processQueue(): Promise<void> {
    this.processing = true;

    while (this.queue.length > 0 && this.currentConcurrency < this.maxConcurrency) {
      const request = this.queue.shift();
      if (request) {
        this.currentConcurrency++;
        this.processRequest(request);
      }
    }

    // Continue processing if queue is not empty
    if (this.queue.length > 0) {
      setTimeout(() => this.processQueue(), 100);
    } else {
      this.processing = false;
    }
  }

  /**
   * Process a single request
   */
  private async processRequest(request: () => Promise<void>): Promise<void> {
    try {
      await request();
    } catch (error) {
      console.error('[RequestQueue] Request failed:', error);
    } finally {
      this.currentConcurrency--;
      // Process next request if available
      if (this.queue.length > 0 && this.currentConcurrency < this.maxConcurrency) {
        this.processQueue();
      }
    }
  }

  /**
   * Get current queue size
   */
  getQueueSize(): number {
    return this.queue.length;
  }

  /**
   * Get current concurrency
   */
  getCurrentConcurrency(): number {
    return this.currentConcurrency;
  }
}

/**
 * Circuit breaker pattern for graceful degradation
 */
export class CircuitBreaker {
  private state: 'closed' | 'open' | 'half-open';
  private failureCount: number;
  private failureThreshold: number;
  private resetTimeout: number;
  private lastFailureTime: number;

  constructor(
    failureThreshold: number = 5,
    resetTimeout: number = 30000
  ) {
    this.state = 'closed';
    this.failureCount = 0;
    this.failureThreshold = failureThreshold;
    this.resetTimeout = resetTimeout;
    this.lastFailureTime = 0;
  }

  /**
   * Execute a function with circuit breaker protection
   */
  async execute<T>(
    fn: () => Promise<T>,
    fallback: () => T | Promise<T>
  ): Promise<T> {
    switch (this.state) {
      case 'open':
        // Check if reset timeout has passed
        if (Date.now() - this.lastFailureTime > this.resetTimeout) {
          this.state = 'half-open';
        } else {
          return fallback();
        }
        break;

      case 'half-open':
        // Allow one attempt to test if the service is back
        try {
          const result = await fn();
          this.state = 'closed';
          this.failureCount = 0;
          return result;
        } catch (error) {
          this.state = 'open';
          this.lastFailureTime = Date.now();
          return fallback();
        }

      case 'closed':
        try {
          const result = await fn();
          // Reset failure count on success
          this.failureCount = 0;
          return result;
        } catch (error) {
          this.failureCount++;
          if (this.failureCount >= this.failureThreshold) {
            this.state = 'open';
            this.lastFailureTime = Date.now();
          }
          return fallback();
        }
    }
  }

  /**
   * Get current circuit state
   */
  getState(): string {
    return this.state;
  }

  /**
   * Reset the circuit breaker
   */
  reset(): void {
    this.state = 'closed';
    this.failureCount = 0;
  }
}

/**
 * High traffic detection and response
 */
export function isHighTrafficResponse(response: Response): boolean {
  return response.status === 429 ||
         response.status === 503 ||
         response.status === 502;
}

/**
 * Create a high traffic response with retry-after header
 */
export function createHighTrafficResponse(
  message: string = 'We are currently experiencing high traffic. Please try again shortly.',
  retryAfter: number = 30
): NextResponse {
  return NextResponse.json(
    {
      success: false,
      message,
      retryAfter
    },
    {
      status: 503,
      headers: {
        'Retry-After': retryAfter.toString(),
        'X-RateLimit-Limit': '0',
        'X-RateLimit-Remaining': '0'
      }
    }
  );
}