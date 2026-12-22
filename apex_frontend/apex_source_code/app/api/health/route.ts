import { NextRequest, NextResponse } from 'next/server';
import { API_PATHS } from '@/lib/config/constants';
import { requireJWT, getJWTFromRequest } from '@/lib/auth/jwt-middleware';

// Force dynamic rendering since we use headers and JWT validation
export const dynamic = 'force-dynamic';

export async function GET(request: NextRequest) {
  // Log incoming request at the start
  console.log("[API REQUEST] /api/health", {
    method: 'GET',
    url: request.url,
    headers: {
      'authorization': request.headers.get('authorization') ? 'Bearer ***' : null,
    },
  });

  try {
    // Validate JWT token
    const jwtError = await requireJWT(request);
    if (jwtError) {
      console.log("[API RESPONSE] /api/health", {
        status: jwtError.status,
        error: "JWT validation failed",
      });
      return jwtError;
    }

    // Get JWT token for forwarding to backend
    const jwtToken = await getJWTFromRequest(request);

    // Build headers with JWT token
    const headers: HeadersInit = {};
    if (jwtToken) {
      headers['Authorization'] = `Bearer ${jwtToken}`;
    }

    // Log request
    console.log("[API REQUEST] /api/health -> backend", {
      method: 'GET',
      url: API_PATHS.healthCheck,
      headers: { ...headers, Authorization: jwtToken ? "Bearer ***" : undefined },
    });
console.log("/api/health -> backend port checking",`${API_PATHS.healthCheck}`)
    const response = await fetch(`${API_PATHS.healthCheck}`, {
      method: 'GET',
      headers,
    });

    // Log response
    const data = await response.json().catch(() => null);
    console.log("[API RESPONSE] /api/health -> backend", {
      status: response.status,
      statusText: response.statusText,
      headers: Object.fromEntries(response.headers.entries()),
      ok: response.ok,
      data,
    });

    if (!response.ok) {
      throw new Error(`Health check API error: ${response.status} ${response.statusText}`);
    }

    console.log("[API RESPONSE] /api/health", {
      status: 200,
      success: true,
      data,
    });

    return NextResponse.json({ success: true, data: data });
  } catch (error) {
    console.error("[API ERROR] /api/health", error);
    const errorMessage = error instanceof Error ? error.message : "Internal Server Error";
    console.log("[API RESPONSE] /api/health", {
      status: 500,
      error: errorMessage,
    });
    return NextResponse.json({ success: false, message: errorMessage }, { status: 500 });
  }
}
