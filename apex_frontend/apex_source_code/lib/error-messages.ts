/**
 * Error message mappings for standardized error codes
 * Shows user-friendly messages on UI while logging detailed errors to console
 */

import { ErrorCodes, type ErrorCode } from './error-codes';

export const ErrorMessages: { [key in ErrorCode]?: string } = {
  // LLM/Backend Errors - Display 500 on UI
  [ErrorCodes.LLM_500_INTERNAL_ERROR.code as ErrorCode]: 'We are currently experiencing heavy traffic. Please wait a moment and try again.',
  [ErrorCodes.LLM_500_TIMEOUT.code as ErrorCode]: 'The AI response took too long. Please try again.',
  [ErrorCodes.LLM_500_RATE_LIMIT.code as ErrorCode]: 'Too many requests to our AI service. Please wait and try again.',
  [ErrorCodes.LLM_500_INVALID_RESPONSE.code as ErrorCode]: 'The AI service returned an invalid response. Please try again.',
  [ErrorCodes.LLM_500_SERVICE_UNAVAILABLE.code as ErrorCode]: 'AI service is temporarily unavailable. Please try again later.',
  [ErrorCodes.LLM_500_AUTHENTICATION_FAILED.code as ErrorCode]: 'AI service authentication failed. Please log in again.',

  // UI Feature Errors - Display 400 on UI
  [ErrorCodes.UI_400_FEATURE_DISABLED.code as ErrorCode]: 'This feature is currently disabled.',
  [ErrorCodes.UI_400_FEATURE_UNAVAILABLE.code as ErrorCode]: 'This feature is temporarily unavailable.',
  [ErrorCodes.UI_400_INVALID_INPUT.code as ErrorCode]: 'Please check your input and try again.',
  [ErrorCodes.UI_400_REQUIREMENTS_NOT_MET.code as ErrorCode]: 'You need to complete the previous steps first.',
  [ErrorCodes.UI_400_PERMISSION_DENIED.code as ErrorCode]: 'You do not have permission to use this feature.',
  [ErrorCodes.UI_400_DEPENDENCY_FAILED.code as ErrorCode]: 'A required service for this feature is unavailable.',

  // API/Network Errors - Display actual HTTP status codes
  [ErrorCodes.API_401_UNAUTHORIZED.code as ErrorCode]: 'Your session has expired. Please log in again.',
  [ErrorCodes.API_403_FORBIDDEN.code as ErrorCode]: 'You do not have permission to perform this action.',
  [ErrorCodes.API_404_NOT_FOUND.code as ErrorCode]: 'The requested resource was not found.',
  [ErrorCodes.API_429_RATE_LIMIT.code as ErrorCode]: 'Too many requests. Please wait a moment and try again.',
  [ErrorCodes.API_502_BAD_GATEWAY.code as ErrorCode]: 'The server encountered an error. Please try again.',
  [ErrorCodes.API_503_SERVICE_UNAVAILABLE.code as ErrorCode]: 'Service is temporarily unavailable. Please try again later.',

  // Client-Side Errors - Display 400 on UI
  [ErrorCodes.CLIENT_400_NETWORK_ERROR.code as ErrorCode]: 'Unable to connect to the server. Please check your connection.',
  [ErrorCodes.CLIENT_400_TIMEOUT.code as ErrorCode]: 'The request timed out. Please try again.',
  [ErrorCodes.CLIENT_400_INVALID_RESPONSE.code as ErrorCode]: 'Received an invalid response from the server.',
  [ErrorCodes.CLIENT_400_PARSING_ERROR.code as ErrorCode]: 'Failed to process the server response.',

  // HTTP Error - Display 500 on UI
  [ErrorCodes.HTTP_ERROR.code as ErrorCode]: 'The server encountered an error. Please try again.',

  // Network Error - Display 400 on UI
  [ErrorCodes.NETWORK_ERROR.code as ErrorCode]: 'Unable to connect to the server. Please check your connection.',

  // Request Timeout - Display 400 on UI
  [ErrorCodes.REQUEST_TIMEOUT.code as ErrorCode]: 'The request timed out. Please try again.',

  // PDF Errors
  [ErrorCodes.PDF_GENERATION_ERROR.code as ErrorCode]: 'PDF generation failed. Please try again or contact support if the problem persists.',
  [ErrorCodes.PDF_DOWNLOAD_ERROR.code as ErrorCode]: 'PDF download failed. Please try again.',
  [ErrorCodes.PDF_PREVIEW_ERROR.code as ErrorCode]: 'PDF preview failed. Please try again.',
  [ErrorCodes.PDF_SERVICE_UNAVAILABLE.code as ErrorCode]: 'PDF service is unavailable. Please try again later.',
  [ErrorCodes.PDF_FORMAT_ERROR.code as ErrorCode]: 'Invalid PDF format. Please check your input and try again.',
  [ErrorCodes.PDF_EMPTY_CONTENT_ERROR.code as ErrorCode]: 'PDF content cannot be empty. Please provide content to generate the PDF.',
  [ErrorCodes.PDF_SIZE_LIMIT_ERROR.code as ErrorCode]: 'PDF file size exceeds the limit. Please reduce the content size.',
  [ErrorCodes.PDF_CONVERSION_ERROR.code as ErrorCode]: 'PDF conversion failed. Please try a different format.',
  [ErrorCodes.PDF_RENDERING_ERROR.code as ErrorCode]: 'PDF rendering failed. Please try again.',
  [ErrorCodes.PDF_AUTHENTICATION_ERROR.code as ErrorCode]: 'PDF service authentication failed. Please log in again.',

  // Unknown Error - Display 500 on UI
  [ErrorCodes.UNKNOWN_ERROR.code as ErrorCode]: 'An unexpected error occurred. Please try again.',
};

export function getErrorMessage(errorCode: ErrorCode): string {
  return ErrorMessages[errorCode] || 'We are currently experiencing heavy traffic. Please wait a moment and try again.';
}