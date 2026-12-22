/**
 * Traffic Control Configuration
 *
 * This file contains configuration settings for rate limiting,
 * circuit breakers, and other traffic control mechanisms.
 */

import { RateLimitConfig } from '@/lib/api/traffic-control';

/**
 * Traffic control configuration interface
 */
export interface TrafficControlConfig {
  /**
   * Rate limiting configurations
   */
  rateLimits: {
    /**
     * API endpoints rate limiting
     */
    api: RateLimitConfig;

    /**
     * Chat endpoints rate limiting
     */
    chat: RateLimitConfig;

    /**
     * Health check endpoints (no rate limiting)
     */
    healthCheck: RateLimitConfig;

    /**
     * Authentication endpoints
     */
    auth: RateLimitConfig;

    /**
     * File upload endpoints
     */
    upload: RateLimitConfig;
  };

  /**
   * Circuit breaker configurations
   */
  circuitBreakers: {
    /**
     * Backend API circuit breaker
     */
    backendApi: {
      failureThreshold: number;
      resetTimeout: number;
    };

    /**
     * Chat service circuit breaker
     */
    chatService: {
      failureThreshold: number;
      resetTimeout: number;
    };
  };

  /**
   * Queue configurations
   */
  queues: {
    /**
     * Request queue for high traffic scenarios
     */
    requestQueue: {
      maxConcurrency: number;
    };

    /**
     * Chat request queue
     */
    chatQueue: {
      maxConcurrency: number;
    };
  };

  /**
   * High traffic detection thresholds
   */
  highTrafficThresholds: {
    /**
     * Requests per minute threshold
     */
    requestsPerMinute: number;

    /**
     * Concurrent requests threshold
     */
    concurrentRequests: number;

    /**
     * Error rate threshold (percentage)
     */
    errorRate: number;
  };

  /**
   * Graceful degradation settings
   */
  gracefulDegradation: {
    /**
     * Enable graceful degradation mode
     */
    enabled: boolean;

    /**
     * Response message for degraded service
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
  };
}

/**
 * Default traffic control configuration
 */
export const defaultTrafficControlConfig: TrafficControlConfig = {
  rateLimits: {
    api: {
      windowMs: 30 * 1000,       // 30 seconds
      maxRequests: 100,         // 100 requests per 30 seconds
      message: 'API rate limit exceeded. Please try again later.',
      statusCode: 429
    },

    chat: {
      windowMs: 60 * 1000,       // 60 seconds
      maxRequests: 40,          // 40 requests per 60 seconds
      message: 'Chat service is currently busy. Please try again shortly.',
      statusCode: 429
    },

    healthCheck: {
      windowMs: 60 * 1000,       // 1 minute
      maxRequests: 1000,        // High limit for health checks
      message: 'Health check rate limit exceeded.',
      statusCode: 429
    },

    auth: {
      windowMs: 60 * 1000,       // 1 minute
      maxRequests: 30,          // 30 auth requests per minute
      message: 'Too many authentication attempts. Please try again later.',
      statusCode: 429
    },

    upload: {
      windowMs: 60 * 1000,       // 1 minute
      maxRequests: 10,          // 10 uploads per minute
      message: 'File upload limit exceeded. Please try again later.',
      statusCode: 429
    }
  },

  circuitBreakers: {
    backendApi: {
      failureThreshold: 5,      // Open circuit after 5 failures
      resetTimeout: 30000       // Reset after 30 seconds
    },

    chatService: {
      failureThreshold: 3,      // Open circuit after 3 failures
      resetTimeout: 15000       // Reset after 15 seconds
    }
  },

  queues: {
    requestQueue: {
      maxConcurrency: 10        // Max 10 concurrent requests
    },

    chatQueue: {
      maxConcurrency: 5         // Max 5 concurrent chat requests
    }
  },

  highTrafficThresholds: {
    requestsPerMinute: 1000,    // 1000 requests per minute
    concurrentRequests: 50,     // 50 concurrent requests
    errorRate: 10               // 10% error rate
  },

  gracefulDegradation: {
    enabled: true,
    message: 'We are currently experiencing high traffic. Please try again shortly.',
    minRetryDelay: 5,           // 5 seconds
    maxRetryDelay: 60           // 60 seconds
  }
};

/**
 * Get traffic control configuration from environment variables
 */
export function getTrafficControlConfig(): TrafficControlConfig {
  return {
    rateLimits: {
      api: {
        windowMs: parseInt(process.env.RATE_LIMIT_API_WINDOW_MS || '15000', 10),
        maxRequests: parseInt(process.env.RATE_LIMIT_API_MAX_REQUESTS || '50', 10),
        message: process.env.RATE_LIMIT_API_MESSAGE || defaultTrafficControlConfig.rateLimits.api.message,
        statusCode: parseInt(process.env.RATE_LIMIT_API_STATUS_CODE || '429', 10)
      },

      chat: {
        windowMs: parseInt(process.env.RATE_LIMIT_CHAT_WINDOW_MS || '30000', 10),
        maxRequests: parseInt(process.env.RATE_LIMIT_CHAT_MAX_REQUESTS || '20', 10),
        message: process.env.RATE_LIMIT_CHAT_MESSAGE || defaultTrafficControlConfig.rateLimits.chat.message,
        statusCode: parseInt(process.env.RATE_LIMIT_CHAT_STATUS_CODE || '429', 10)
      },

      healthCheck: {
        windowMs: parseInt(process.env.RATE_LIMIT_HEALTH_WINDOW_MS || '60000', 10),
        maxRequests: parseInt(process.env.RATE_LIMIT_HEALTH_MAX_REQUESTS || '1000', 10),
        message: process.env.RATE_LIMIT_HEALTH_MESSAGE || defaultTrafficControlConfig.rateLimits.healthCheck.message,
        statusCode: parseInt(process.env.RATE_LIMIT_HEALTH_STATUS_CODE || '429', 10)
      },

      auth: {
        windowMs: parseInt(process.env.RATE_LIMIT_AUTH_WINDOW_MS || '60000', 10),
        maxRequests: parseInt(process.env.RATE_LIMIT_AUTH_MAX_REQUESTS || '30', 10),
        message: process.env.RATE_LIMIT_AUTH_MESSAGE || defaultTrafficControlConfig.rateLimits.auth.message,
        statusCode: parseInt(process.env.RATE_LIMIT_AUTH_STATUS_CODE || '429', 10)
      },

      upload: {
        windowMs: parseInt(process.env.RATE_LIMIT_UPLOAD_WINDOW_MS || '60000', 10),
        maxRequests: parseInt(process.env.RATE_LIMIT_UPLOAD_MAX_REQUESTS || '10', 10),
        message: process.env.RATE_LIMIT_UPLOAD_MESSAGE || defaultTrafficControlConfig.rateLimits.upload.message,
        statusCode: parseInt(process.env.RATE_LIMIT_UPLOAD_STATUS_CODE || '429', 10)
      }
    },

    circuitBreakers: {
      backendApi: {
        failureThreshold: parseInt(process.env.CIRCUIT_BREAKER_API_FAILURE_THRESHOLD || '5', 10),
        resetTimeout: parseInt(process.env.CIRCUIT_BREAKER_API_RESET_TIMEOUT || '30000', 10)
      },

      chatService: {
        failureThreshold: parseInt(process.env.CIRCUIT_BREAKER_CHAT_FAILURE_THRESHOLD || '3', 10),
        resetTimeout: parseInt(process.env.CIRCUIT_BREAKER_CHAT_RESET_TIMEOUT || '15000', 10)
      }
    },

    queues: {
      requestQueue: {
        maxConcurrency: parseInt(process.env.QUEUE_REQUEST_MAX_CONCURRENCY || '10', 10)
      },

      chatQueue: {
        maxConcurrency: parseInt(process.env.QUEUE_CHAT_MAX_CONCURRENCY || '5', 10)
      }
    },

    highTrafficThresholds: {
      requestsPerMinute: parseInt(process.env.HIGH_TRAFFIC_REQUESTS_PER_MINUTE || '1000', 10),
      concurrentRequests: parseInt(process.env.HIGH_TRAFFIC_CONCURRENT_REQUESTS || '50', 10),
      errorRate: parseInt(process.env.HIGH_TRAFFIC_ERROR_RATE || '10', 10)
    },

    gracefulDegradation: {
      enabled: process.env.GRACEFUL_DEGRADATION_ENABLED !== 'false',
      message: process.env.GRACEFUL_DEGRADATION_MESSAGE || defaultTrafficControlConfig.gracefulDegradation.message,
      minRetryDelay: parseInt(process.env.GRACEFUL_DEGRADATION_MIN_RETRY_DELAY || '5', 10),
      maxRetryDelay: parseInt(process.env.GRACEFUL_DEGRADATION_MAX_RETRY_DELAY || '60', 10)
    }
  };
}

/**
 * Get rate limit configuration for a specific route
 */
export function getRateLimitConfigForRoute(route: string): RateLimitConfig {
  const config = getTrafficControlConfig();

  if (route.includes('/chat')) {
    return config.rateLimits.chat;
  } else if (route.includes('/auth') || route.includes('/login') || route.includes('/jwt')) {
    return config.rateLimits.auth;
  } else if (route.includes('/upload')) {
    return config.rateLimits.upload;
  } else if (route.includes('/health')) {
    return config.rateLimits.healthCheck;
  }

  return config.rateLimits.api;
}