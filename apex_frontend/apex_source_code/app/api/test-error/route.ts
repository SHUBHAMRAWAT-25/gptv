/**
 * Test endpoint to simulate API errors and verify error handling
 * This endpoint simulates various error scenarios for testing purposes
 */

import { NextRequest, NextResponse } from 'next/server';
import { createUserFriendlyErrorResponse, sanitizeErrorForUser } from '@/lib/api/error-handler';

// GET handler for easy testing
export async function GET(request: NextRequest) {
  // Return a 500 internal server error to test error handling
  const errorText = 'Simulated internal server error for testing purposes';
  
  console.log('[TEST ERROR] Simulating internal server error via GET', {
    status: 500,
    error: errorText
  });
  
  return createUserFriendlyErrorResponse(
    sanitizeErrorForUser(errorText),
    500,
    `Test API error: 500 Internal Server Error. ${errorText}`,
    'test-get-error-001'
  );
}

export async function POST(request: NextRequest) {
  const { errorType, errorCode, errorMessage, includeRequestId } = await request.json();

  // Simulate different error scenarios
  switch (errorType) {
    case 'invalid_login_id':
      return simulateInvalidLoginIdError(errorCode, errorMessage, includeRequestId);

    case 'high_traffic':
      return simulateHighTrafficError();

    case 'validation_error':
      return simulateValidationError(errorMessage);

    case 'bad_request':
      return simulateBadRequestError(errorMessage);

    case 'unauthorized':
      return simulateUnauthorizedError();

    case 'forbidden':
      return simulateForbiddenError();

    case 'internal_server_error':
      return simulateInternalServerError();

    default:
      return NextResponse.json(
        { success: false, message: 'Unknown error type' },
        { status: 400 }
      );
  }
}

/**
 * Simulate INVALID_LOGIN_ID error (like the one in the screenshot)
 */
function simulateInvalidLoginIdError(errorCode: string, errorMessage: string, includeRequestId: boolean) {
  const requestId = includeRequestId ? 'test-request-12345' : undefined;

  // This simulates the exact error from the screenshot
  const backendError = {
    success: false,
    error_code: errorCode || 'INVALID_LOGIN_ID',
    message: errorMessage || 'login_id is missing or contains invalid characters.',
    request_id: requestId || '5f8a05e0f3654d6898eef9a929d4d398'
  };

  const errorText = JSON.stringify(backendError);

  // Log the error (as the real API would)
  console.log('[TEST ERROR] Simulating INVALID_LOGIN_ID error', {
    status: 400,
    error: errorText
  });

  // Return user-friendly response with technical details in headers
  return createUserFriendlyErrorResponse(
    sanitizeErrorForUser(errorText),
    400,
    `Test API error: 400 Bad Request. ${errorText}`,
    requestId
  );
}

/**
 * Simulate high traffic error
 */
function simulateHighTrafficError() {
  const errorText = JSON.stringify({
    success: false,
    error_code: 'SERVICE_BUSY',
    message: 'Service is currently experiencing high traffic. Please try again later.',
    request_id: 'high-traffic-67890'
  });

  console.log('[TEST ERROR] Simulating high traffic error', {
    status: 503,
    error: errorText
  });

  return createUserFriendlyErrorResponse(
    sanitizeErrorForUser(errorText),
    503,
    `Test API error: 503 Service Unavailable. ${errorText}`,
    'high-traffic-67890'
  );
}

/**
 * Simulate validation error
 */
function simulateValidationError(message: string) {
  const errorText = JSON.stringify({
    success: false,
    error_code: 'VALIDATION_ERROR',
    message: message || 'Validation failed. Please check your input.',
    request_id: 'validation-error-11111'
  });

  console.log('[TEST ERROR] Simulating validation error', {
    status: 422,
    error: errorText
  });

  return createUserFriendlyErrorResponse(
    sanitizeErrorForUser(errorText),
    422,
    `Test API error: 422 Unprocessable Entity. ${errorText}`,
    'validation-error-11111'
  );
}

/**
 * Simulate bad request error
 */
function simulateBadRequestError(message: string) {
  const errorText = JSON.stringify({
    success: false,
    error_code: 'BAD_REQUEST',
    message: message || 'The request was malformed.',
    request_id: 'bad-request-22222'
  });

  console.log('[TEST ERROR] Simulating bad request error', {
    status: 400,
    error: errorText
  });

  return createUserFriendlyErrorResponse(
    sanitizeErrorForUser(errorText),
    400,
    `Test API error: 400 Bad Request. ${errorText}`,
    'bad-request-22222'
  );
}

/**
 * Simulate unauthorized error
 */
function simulateUnauthorizedError() {
  const errorText = JSON.stringify({
    success: false,
    error_code: 'UNAUTHORIZED',
    message: 'Authentication failed. Please login again.',
    request_id: 'unauthorized-33333'
  });

  console.log('[TEST ERROR] Simulating unauthorized error', {
    status: 401,
    error: errorText
  });

  return createUserFriendlyErrorResponse(
    sanitizeErrorForUser(errorText),
    401,
    `Test API error: 401 Unauthorized. ${errorText}`,
    'unauthorized-33333'
  );
}

/**
 * Simulate forbidden error
 */
function simulateForbiddenError() {
  const errorText = JSON.stringify({
    success: false,
    error_code: 'FORBIDDEN',
    message: 'You do not have permission to access this resource.',
    request_id: 'forbidden-44444'
  });

  console.log('[TEST ERROR] Simulating forbidden error', {
    status: 403,
    error: errorText
  });

  return createUserFriendlyErrorResponse(
    sanitizeErrorForUser(errorText),
    403,
    `Test API error: 403 Forbidden. ${errorText}`,
    'forbidden-44444'
  );
}

/**
 * Simulate internal server error
 */
function simulateInternalServerError() {
  const errorText = 'Internal server error occurred';

  console.log('[TEST ERROR] Simulating internal server error', {
    status: 500,
    error: errorText
  });

  return createUserFriendlyErrorResponse(
    sanitizeErrorForUser(errorText),
    500,
    `Test API error: 500 Internal Server Error. ${errorText}`,
    'internal-error-55555'
  );
}