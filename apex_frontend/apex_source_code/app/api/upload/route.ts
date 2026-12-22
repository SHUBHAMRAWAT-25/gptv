import { NextRequest, NextResponse } from 'next/server';
import { API_PATHS } from '@/lib/config/constants';
import { requireJWT, getJWTFromRequest } from '@/lib/auth/jwt-middleware';
import { sanitizeForLogging } from '@/lib/api/api-client';
import {
  createUserFriendlyErrorResponse,
  logErrorForDebugging,
  messageForHttpStatus,
  parseBackendErrorText,
} from '@/lib/api/error-handler';

export async function POST(request: NextRequest) {
  // Log incoming request at the start
  console.log("[API REQUEST] /api/upload", {
    method: 'POST',
    url: request.url,
    headers: {
      'authorization': request.headers.get('authorization') ? 'Bearer ***' : null,
      'content-type': request.headers.get('content-type'),
    },
  });

  try {
    // Validate JWT token
    const jwtError = await requireJWT(request);
    if (jwtError) {
      console.log("[API RESPONSE] /api/upload", {
        status: jwtError.status,
        error: "JWT validation failed",
      });
      return jwtError;
    }

    // Get JWT token for forwarding to backend
    const jwtToken = await getJWTFromRequest(request);

    const formData = await request.formData();
    const file = formData.get('file') as File;
    const userId = formData.get('userId') as string | null;
    const sessionId = formData.get('sessionId') as string | null;
    const usecase_id = formData.get('useCase') as string | null;

    if (!file) {
      return NextResponse.json(
        { success: false, message: "No file provided" },
        { status: 400 }
      );
    }

    // Create FormData for backend request
    const backendFormData = new FormData();
    backendFormData.append('uploaded_file', file);

    // Build URL with required query parameters
    const url = new URL(`${API_PATHS.uploadFile}`);
    url.searchParams.append('login_id', userId || 'default_user');
    url.searchParams.append('session_id', sessionId || '00000000-0000-0000-0000-000000000000');
    url.searchParams.append('usecase_id', usecase_id || 'chat');
    url.searchParams.append('filename', file.name);

    // Build headers with JWT token (don't set Content-Type for FormData)
    const headers = {};
    if (jwtToken) {
      headers['Authorization'] = `Bearer ${jwtToken}`;
    }

    // Log request with sanitized filename to prevent log injection
    const sanitizedFilename = sanitizeForLogging(file.name);
    console.log("[API REQUEST] /api/upload -> backend", {
      method: 'POST',
      url: url.toString(),
      headers: { ...headers, Authorization: jwtToken ? "Bearer ***" : undefined },
      file: {
        name: sanitizedFilename,
        size: file.size,
        type: file.type,
      },
      queryParams: {
        login_id: userId || 'default_user',
        session_id: sessionId || '00000000-0000-0000-0000-000000000000',
        usecase_id: usecase_id || 'chat',
        filename: sanitizedFilename,
      },
    });

    // Call the backend API
    const response = await fetch(url.toString(), {
      method: 'POST',
      headers,
      body: backendFormData,
    });

    // Log response
    console.log("[API RESPONSE] /api/upload -> backend", {
      status: response.status,
      statusText: response.statusText,
      headers: Object.fromEntries(response.headers.entries()),
      ok: response.ok,
    });

    // Handle 422 Validation Error
    if (response.status === 422) {
      let errorMessage = "Validation error occurred";
      try {
        const errorData = await response.json();
        if (errorData.detail && errorData.detail.length > 0) {
          errorMessage = errorData.detail.map((err: any) => err.msg).join(", ");
        }
      } catch (parseError) {
        const errorText = await response.text().catch(() => "");
        if (errorText) {
          errorMessage = errorText;
        }
      }
      console.log("[API RESPONSE] /api/upload", {
        status: 422,
        error: errorMessage,
      });
      return NextResponse.json(
        { success: false, message: errorMessage },
        { status: 422 }
      );
    }

    if (!response.ok) {
      const errorText = await response.text().catch(() => "");
      let requestId: string | undefined;
      try {
        const parsed = errorText ? (JSON.parse(errorText) as { request_id?: string }) : null;
        requestId = parsed?.request_id;
      } catch {
        /* ignore */
      }

      const userMessage =
        parseBackendErrorText(errorText) ?? messageForHttpStatus(response.status);
      const errorMessage = `Upload file API error: ${response.status} ${response.statusText}. ${errorText}`;
      logErrorForDebugging(errorMessage, "POST /api/upload");

      return createUserFriendlyErrorResponse(
        userMessage,
        response.status,
        errorMessage,
        requestId
      );
    }

    const data = await response.json();
    console.log("[API RESPONSE] /api/upload -> backend - data:", data);
    
    console.log("[API RESPONSE] /api/upload", {
      status: 200,
      success: true,
      data,
    });
    
    return NextResponse.json({ success: true, data });
  } catch (error) {
    console.error("[API ERROR] /api/upload", error);
    const errorMessage = error instanceof Error ? error.message : "Internal Server Error";
    console.log("[API RESPONSE] /api/upload", {
      status: 500,
      error: errorMessage,
    });
    return NextResponse.json(
      { success: false, message: errorMessage },
      { status: 500 }
    );
  }
}
