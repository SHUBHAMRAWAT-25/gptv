import { NextRequest, NextResponse } from 'next/server';
import { requireJWT, getJWTFromRequest } from '@/lib/auth/jwt-middleware';

/**
 * Wrapper utility for consistent API proxying through Next.js.
 * This ensures all API calls go through the Next.js server, avoiding
 * network access issues when deployed to production.
 *
 * @param request - The Next.js request object
 * @param backendUrl - The backend URL to proxy to
 * @param options - Configuration options for the API call
 * @returns NextResponse with the backend response or error
 */
export async function wrapApiCall(
  request: NextRequest,
  backendUrl: string,
  options: {
    method?: 'GET' | 'POST' | 'PUT' | 'DELETE';
    body?: any;
    queryParams?: Record<string, string | number | boolean | null>;
    requireAuth?: boolean;
    headers?: Record<string, string>;
  } = {}
) {
  const {
    method = 'GET',
    body = null,
    queryParams = {},
    requireAuth = true,
    headers = {},
  } = options;

  // Log incoming request
  console.log(`[API REQUEST] ${request.nextUrl.pathname}`, {
    method,
    url: request.url,
    queryParams: Object.fromEntries(request.nextUrl.searchParams.entries()),
    headers: {
      'authorization': request.headers.get('authorization') ? 'Bearer ***' : null,
    },
  });

  try {
    // Validate JWT token if required
    if (requireAuth) {
      const jwtError = await requireJWT(request);
      if (jwtError) {
        console.log(`[API RESPONSE] ${request.nextUrl.pathname}`, {
          status: jwtError.status,
          error: "JWT validation failed",
        });
        return jwtError;
      }
    }

    // Get JWT token for forwarding to backend
    const jwtToken = requireAuth ? await getJWTFromRequest(request) : null;

    // Build headers with JWT token
    const requestHeaders: HeadersInit = {
      'Content-Type': 'application/json',
      ...headers,
    };
    if (jwtToken) {
      requestHeaders['Authorization'] = `Bearer ${jwtToken}`;
    }

    // Build final URL with query parameters
    const url = new URL(backendUrl);
    Object.entries(queryParams).forEach(([key, value]) => {
      if (value !== undefined && value !== null) {
        url.searchParams.append(key, String(value));
      }
    });

    // Log backend request
    console.log(`[API REQUEST] ${request.nextUrl.pathname} -> backend`, {
      method,
      url: url.toString(),
      headers: { ...requestHeaders, Authorization: jwtToken ? "Bearer ***" : undefined },
      body,
    });

    // Make the backend request
    const response = await fetch(url.toString(), {
      method,
      headers: requestHeaders,
      body: body ? JSON.stringify(body) : undefined,
      cache: 'no-store',
    });

    // Log backend response
    console.log(`[API RESPONSE] ${request.nextUrl.pathname} -> backend`, {
      status: response.status,
      statusText: response.statusText,
      headers: Object.fromEntries(response.headers.entries()),
      ok: response.ok,
    });

    // Handle errors
    if (!response.ok) {
      const errorText = await response.text().catch(() => "");
      const errorMessage = `API error: ${response.status} ${response.statusText}. ${errorText}`;
      console.error(`[API ERROR] ${request.nextUrl.pathname}`, errorMessage);

      return NextResponse.json(
        { success: false, message: errorMessage },
        { status: response.status }
      );
    }

    // Return successful response
    const data = await response.json().catch(() => null);
    console.log(`[API RESPONSE] ${request.nextUrl.pathname}`, {
      status: 200,
      success: true,
    });

    return NextResponse.json({ success: true, data });

  } catch (error) {
    const errorMessage = error instanceof Error ? error.message : "Internal Server Error";
    console.error(`[API ERROR] ${request.nextUrl.pathname}`, error);
    console.log(`[API RESPONSE] ${request.nextUrl.pathname}`, {
      status: 500,
      error: errorMessage,
    });

    return NextResponse.json(
      { success: false, message: errorMessage },
      { status: 500 }
    );
  }
}