/**
 * Standardized Error Codes for the Application
 *
 * UI Display: Show only numeric codes (500, 400, etc.)
 * Console/Backend: Show detailed error codes for debugging
 * User Messages: Always show global user-friendly messages
 */

export const ErrorCodes = {
  // LLM/Backend Errors - Display as 500 on UI
  LLM_500_INTERNAL_ERROR: { code: 'LLM_500_INTERNAL_ERROR', display: 500 },
  LLM_500_TIMEOUT: { code: 'LLM_500_TIMEOUT', display: 500 },
  LLM_500_RATE_LIMIT: { code: 'LLM_500_RATE_LIMIT', display: 500 },
  LLM_500_INVALID_RESPONSE: { code: 'LLM_500_INVALID_RESPONSE', display: 500 },
  LLM_500_SERVICE_UNAVAILABLE: { code: 'LLM_500_SERVICE_UNAVAILABLE', display: 500 },
  LLM_500_AUTHENTICATION_FAILED: { code: 'LLM_500_AUTHENTICATION_FAILED', display: 500 },

  // UI Feature Errors - Display as 400 on UI
  UI_400_FEATURE_DISABLED: { code: 'UI_400_FEATURE_DISABLED', display: 400 },
  UI_400_FEATURE_UNAVAILABLE: { code: 'UI_400_FEATURE_UNAVAILABLE', display: 400 },
  UI_400_INVALID_INPUT: { code: 'UI_400_INVALID_INPUT', display: 400 },
  UI_400_REQUIREMENTS_NOT_MET: { code: 'UI_400_REQUIREMENTS_NOT_MET', display: 400 },
  UI_400_PERMISSION_DENIED: { code: 'UI_400_PERMISSION_DENIED', display: 400 },
  UI_400_DEPENDENCY_FAILED: { code: 'UI_400_DEPENDENCY_FAILED', display: 400 },

  // API/Network Errors - Display actual HTTP status codes
  API_401_UNAUTHORIZED: { code: 'API_401_UNAUTHORIZED', display: 401 },
  API_403_FORBIDDEN: { code: 'API_403_FORBIDDEN', display: 403 },
  API_404_NOT_FOUND: { code: 'API_404_NOT_FOUND', display: 404 },
  API_429_RATE_LIMIT: { code: 'API_429_RATE_LIMIT', display: 429 },
  API_502_BAD_GATEWAY: { code: 'API_502_BAD_GATEWAY', display: 502 },
  API_503_SERVICE_UNAVAILABLE: { code: 'API_503_SERVICE_UNAVAILABLE', display: 503 },
  HTTP_ERROR: { code: 'HTTP_ERROR', display: 500 },
  NETWORK_ERROR: { code: 'NETWORK_ERROR', display: 400 },
  REQUEST_TIMEOUT: { code: 'REQUEST_TIMEOUT', display: 400 },

  // PDF Errors - Display as 500 on UI
  PDF_GENERATION_ERROR: { code: 'PDF_GENERATION_ERROR', display: 500 },
  PDF_DOWNLOAD_ERROR: { code: 'PDF_DOWNLOAD_ERROR', display: 500 },
  PDF_PREVIEW_ERROR: { code: 'PDF_PREVIEW_ERROR', display: 500 },
  PDF_SERVICE_UNAVAILABLE: { code: 'PDF_SERVICE_UNAVAILABLE', display: 503 },
  PDF_FORMAT_ERROR: { code: 'PDF_FORMAT_ERROR', display: 400 },
  PDF_EMPTY_CONTENT_ERROR: { code: 'PDF_EMPTY_CONTENT_ERROR', display: 400 },
  PDF_SIZE_LIMIT_ERROR: { code: 'PDF_SIZE_LIMIT_ERROR', display: 400 },
  PDF_CONVERSION_ERROR: { code: 'PDF_CONVERSION_ERROR', display: 500 },
  PDF_RENDERING_ERROR: { code: 'PDF_RENDERING_ERROR', display: 500 },
  PDF_AUTHENTICATION_ERROR: { code: 'PDF_AUTHENTICATION_ERROR', display: 401 },

  // Client-Side Errors - Display as 400 on UI
  CLIENT_400_NETWORK_ERROR: { code: 'CLIENT_400_NETWORK_ERROR', display: 400 },
  CLIENT_400_TIMEOUT: { code: 'CLIENT_400_TIMEOUT', display: 400 },
  CLIENT_400_INVALID_RESPONSE: { code: 'CLIENT_400_INVALID_RESPONSE', display: 400 },
  CLIENT_400_PARSING_ERROR: { code: 'CLIENT_400_PARSING_ERROR', display: 400 },
  UNKNOWN_ERROR: { code: 'UNKNOWN_ERROR', display: 500 },
} as const;

export type ErrorCode = keyof typeof ErrorCodes;

export function getDisplayCode(errorCode: ErrorCode): number {
  return ErrorCodes[errorCode].display;
}

export function getInternalCode(errorCode: ErrorCode): string {
  return ErrorCodes[errorCode].code;
}