import { NextRequest, NextResponse } from 'next/server';
import { API_PATHS, DEFAULT_LOGIN_ID, NULL_SESSION_UUID } from '@/lib/config/constants';
import { resolveApexBackendBaseUrl } from '@/lib/api/backend-url';
import { requireJWT, getJWTFromRequest } from '@/lib/auth/jwt-middleware';
import { createUserFriendlyErrorResponse, sanitizeErrorForUser, logErrorForDebugging } from '@/lib/api/error-handler';

const API_BASE_URL = resolveApexBackendBaseUrl();

/**
 * GET /api/conversations - List all conversations
 * Query params: user (required), tool_id (optional)
 * Uses session_id from query params and name="*" for listing
 */
export async function GET(request: NextRequest) {
  // Log incoming request at the start
  console.log("[API REQUEST] /api/conversations (GET)", {
    method: 'GET',
    url: request.url,
    queryParams: Object.fromEntries(request.nextUrl.searchParams.entries()),
    headers: {
      'authorization': request.headers.get('authorization') ? 'Bearer ***' : null,
    },
  });

  try {
    // Validate JWT token
    const jwtError = await requireJWT(request);
    if (jwtError) {
      console.log("[API RESPONSE] /api/conversations (GET)", {
        status: jwtError.status,
        error: "JWT validation failed",
      });
      return jwtError;
    }

    // Get JWT token for forwarding to backend
    const jwtToken = await getJWTFromRequest(request);

    const searchParams = request.nextUrl.searchParams;
    const loginId = searchParams.get('user');
    const tool_id = searchParams.get('tool_id');
    const sessionId = searchParams.get('session_id') || NULL_SESSION_UUID;

    // Build the request payload for listing conversations
    // Match the Postman request format: name="*", login_id, session_id
    const conversation = {
      name: "*",
      user: loginId,
      session_id: sessionId,
    };

    // Build headers with JWT token
    const headers: HeadersInit = {
      'Content-Type': 'application/json',
    };
    if (jwtToken) {
      headers['Authorization'] = `Bearer ${jwtToken}`;
    }
 
    // Log request
    console.log("[API REQUEST] /api/conversations (GET) -> backend", {
      method: 'POST',
      url: `${API_BASE_URL}/list-conversations/{Conversation}`,
      headers: { ...headers, Authorization: jwtToken ? "Bearer ***" : undefined },
      body: conversation,
    });

    // Call the backend API to list conversations
    const response = await fetch(`${API_BASE_URL}/conversations?tool_id=${tool_id}&user=${loginId}`, {
      method: 'GET',
      headers,
    });

    // Log response
    const data = await response.json().catch(() => null);
    console.log("[API RESPONSE] /api/conversations (GET) -> backend", {
      status: response.status,
      statusText: response.statusText,
      headers: Object.fromEntries(response.headers.entries()),
      ok: response.ok,
      data,
    });

    if (!response.ok) {
      const errDetail =
        data && typeof data === "object"
          ? JSON.stringify(data)
          : response.statusText;
      const errorText = typeof data === 'object' ? JSON.stringify(data) : response.statusText;
      
      // Log the full error for developers
      logErrorForDebugging(new Error(`List conversations API error: ${response.status} ${response.statusText}. ${errDetail}`), "GET /api/conversations");
      
      // Return user-friendly message, but include technical details in headers
      return createUserFriendlyErrorResponse(
        sanitizeErrorForUser(errorText),
        response.status,
        `List conversations API error: ${response.status} ${response.statusText}. ${errDetail}`
      );
    }
    
    // Handle different response formats
    // The API returns a direct array based on Postman response
    const conversations = Array.isArray(data) ? data : (data.conversations || []);
    
    console.log("[API RESPONSE] /api/conversations (GET)", {
      status: 200,
      success: true,
      dataCount: conversations.length,
    });
    
    return NextResponse.json({ success: true, data: conversations });
  } catch (error) {
    const errorText = error instanceof Error ? error.message : "Internal Server Error";
    
    // Log the full error for developers
    logErrorForDebugging(error, "GET /api/conversations");
    
    // Return user-friendly message, but include technical details in headers
    return createUserFriendlyErrorResponse(
      sanitizeErrorForUser(errorText),
      500,
      `GET /api/conversations error: ${errorText}`
    );
  }
}

/**
 * POST /api/conversations — persist conversation metadata (+ messages from backend session) to Redis
 */
export async function POST(request: NextRequest) {
  try {
    const jwtError = await requireJWT(request);
    if (jwtError) {
      return jwtError;
    }

    const jwtToken = await getJWTFromRequest(request);
    const body = await request.json();

    /** When false, backend keeps existing Redis last_modified (no fake "recent" bump). */
    const bumpActivity = body.bumpActivity !== false;
    const toolId = body.toolId;

    const conversation: Record<string, unknown> = {
      converse_id: body.conversationId ?? body.converse_id ?? null,
      name: body.name ?? null,
      last_modified_time: bumpActivity
        ? (body.lastModifiedTime ?? body.last_modified_time ?? Date.now() / 1000)
        : null,
      login_id: body.loginId ?? body.login_id ?? DEFAULT_LOGIN_ID,
      session_id: body.sessionId ?? body.session_id ?? "",
      bump_activity: bumpActivity,
    };

    // Add toolId to conversation if provided (for routing to correct backend)
    if (toolId) {
      conversation.tool_id = toolId;
    }
    if (typeof body.starred === "boolean") {
      conversation.starred = body.starred;
    }

    const headers: HeadersInit = {
      'Content-Type': 'application/json',
    };
    if (jwtToken) {
      headers['Authorization'] = `Bearer ${jwtToken}`;
    }

    const response = await fetch(`${API_BASE_URL}/save-conversation`, {
      method: 'POST',
      headers,
      body: JSON.stringify(conversation),
    });

    const data = await response.json().catch(() => null);

    if (!response.ok) {
      const errorText = typeof data === 'object' && data && 'detail' in data
        ? JSON.stringify(data)
        : await response.text().catch(() => '');
      
      // Log the full error for developers
      logErrorForDebugging(new Error(`Save conversation failed: ${response.status} ${errorText}`), "POST /api/conversations");
      
      // Return user-friendly message, but include technical details in headers
      return createUserFriendlyErrorResponse(
        sanitizeErrorForUser(errorText),
        response.status,
        `Save conversation failed: ${response.status} ${errorText}`
      );
    }

    return NextResponse.json({ success: true, data });
  } catch (error) {
    const errorText = error instanceof Error ? error.message : 'Internal Server Error';
    
    // Log the full error for developers
    logErrorForDebugging(error, "POST /api/conversations");
    
    // Return user-friendly message, but include technical details in headers
    return createUserFriendlyErrorResponse(
      sanitizeErrorForUser(errorText),
      500,
      `POST /api/conversations error: ${errorText}`
    );
  }
}

export async function DELETE(
  request: NextRequest,
  { params: paramsPromise }: { params: Promise<{ id: string }> }
) {
  const params = await paramsPromise;
  // Log incoming request at the start
  console.log("[API REQUEST] /api/conversations (DELETE)", {
    method: 'DELETE',
    url: request.url,
    queryParams: Object.fromEntries(request.nextUrl.searchParams.entries()),
    headers: {
      'authorization': request.headers.get('authorization') ? 'Bearer ***' : null,
    },
  });

  try {
    // Validate JWT token
    const jwtError = await requireJWT(request);
    if (jwtError) {
      console.log("[API RESPONSE] /api/conversations (DELETE)", {
        status: jwtError.status,
        error: "JWT validation failed",
      });
      return jwtError;
    }

    // Get JWT token for forwarding to backend
    const jwtToken = await getJWTFromRequest(request);

    const conversationId = params.id;
    const searchParams = request.nextUrl.searchParams;
    const loginId = searchParams.get('loginId') || 'default_user';
    const sessionId = searchParams.get('sessionId') || NULL_SESSION_UUID;
    const toolId = searchParams.get('tool_id');

    // Build the request payload
    const conversation: Record<string, unknown> = {
      converse_id: conversationId,
      name: null,
      last_modified_time: null,
      login_id: loginId,
      session_id: sessionId,
    };

    // Add toolId to conversation if provided (for routing to correct backend)
    if (toolId) {
      conversation.tool_id = toolId;
    }

    // Build headers with JWT token
    const headers: HeadersInit = {
      'Content-Type': 'application/json',
    };
    if (jwtToken) {
      headers['Authorization'] = `Bearer ${jwtToken}`;
    }

    // Log request
    console.log("[API REQUEST] /api/conversations (DELETE) -> backend", {
      method: 'POST',
      url: API_PATHS.deleteConversation,
      headers: { ...headers, Authorization: jwtToken ? "Bearer ***" : undefined },
      body: conversation,
    });

    // Call the backend API
    const response = await fetch(`${API_PATHS.deleteConversation}`, {
      method: 'POST',
      headers,
      body: JSON.stringify(conversation),
    });

    // Log response
    console.log("[API RESPONSE] /api/conversations (DELETE) -> backend", {
      status: response.status,
      statusText: response.statusText,
      headers: Object.fromEntries(response.headers.entries()),
      ok: response.ok,
    });

    if (!response.ok) {
      const errorText = await response.text().catch(() => "");
      
      // Log the full error for developers
      logErrorForDebugging(new Error(`Delete conversation API error: ${response.status} ${response.statusText}. ${errorText}`), "DELETE /api/conversations");
      
      // Return user-friendly message, but include technical details in headers
      return createUserFriendlyErrorResponse(
        sanitizeErrorForUser(errorText),
        response.status,
        `Delete conversation API error: ${response.status} ${response.statusText}. ${errorText}`
      );
    }

    console.log("[API RESPONSE] /api/conversations (DELETE)", {
      status: 200,
      success: true,
    });

    return NextResponse.json({ success: true });
  } catch (error) {
    const errorText = error instanceof Error ? error.message : "Internal Server Error";
    
    // Log the full error for developers
    logErrorForDebugging(error, "DELETE /api/conversations");
    
    // Return user-friendly message, but include technical details in headers
    return createUserFriendlyErrorResponse(
      sanitizeErrorForUser(errorText),
      500,
      `DELETE /api/conversations error: ${errorText}`
    );
  }
}