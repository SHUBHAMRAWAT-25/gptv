import { NextRequest, NextResponse } from 'next/server';
import { API_PATHS } from '@/lib/config/constants';
import { requireJWT, getJWTFromRequest } from '@/lib/auth/jwt-middleware';
import { resolveApexBackendBaseUrl } from '@/lib/api/backend-url';

const API_BASE_URL = resolveApexBackendBaseUrl();

export async function GET(
  request: NextRequest,
  { params: paramsPromise }: { params: Promise<{ id: string }> }
) {
  const params = await paramsPromise;
  // Log incoming request at the start
  console.log("[API REQUEST] /api/conversations/[id] (GET)", {
    method: 'GET',
    url: request.url,
    conversationId: params.id,
    queryParams: Object.fromEntries(request.nextUrl.searchParams.entries()),
    headers: {
      'authorization': request.headers.get('authorization') ? 'Bearer ***' : null,
    },
  });

  try {
    // Validate JWT token
    const jwtError = await requireJWT(request);
    if (jwtError) {
      console.log("[API RESPONSE] /api/conversations/[id] (GET)", {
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
    const sessionId = searchParams.get('sessionId') || '00000000-0000-0000-0000-000000000000';

    // Build the request payload with constants as per requirements
    const conversation = {
      converse_id: conversationId,
      name: "string", // Constant as per requirements
      last_modified_time: 0, // Constant as per requirements
      login_id: loginId,
      session_id: sessionId,
    };

    // Use the correct backend API endpoint for loading conversations
    const apiUrl = API_PATHS.loadConversation;
    
    // Build headers with JWT token
    const headers: HeadersInit = {
      'Content-Type': 'application/json',
    };
    if (jwtToken) {
      headers['Authorization'] = `Bearer ${jwtToken}`;
    }

    // Log request
    console.log("[API REQUEST] /api/conversations/[id] (GET) -> backend", {
      method: 'POST',
      url: apiUrl,
      conversationId,
      headers: { ...headers, Authorization: jwtToken ? "Bearer ***" : undefined },
      body: conversation,
    });

    // GET /conversations/{id} — forward login/session so Redis history can restore into session_manager
    const backendUrl = new URL(`${apiUrl}/${encodeURIComponent(conversationId)}`);
    backendUrl.searchParams.set('loginId', loginId);
    backendUrl.searchParams.set('sessionId', sessionId);

    const response = await fetch(backendUrl.toString(), {
      method: 'GET',
      headers,
    });

    // Log response
    const data = await response.json().catch(() => null);
    console.log("[API RESPONSE] /api/conversations/[id] (GET) -> backend", {
      status: response.status,
      statusText: response.statusText,
      headers: Object.fromEntries(response.headers.entries()),
      ok: response.ok,
      data,
    });

    if (response.status === 404) {
      console.log("[API RESPONSE] /api/conversations/[id] (GET)", {
        status: 200,
        success: true,
        data: null,
        note: "Conversation not found (404 from backend)",
      });
      return NextResponse.json({ success: true, data: null });
    }

    if (!response.ok) {
      const errDetail =
        data && typeof data === "object" && "detail" in (data as object)
          ? JSON.stringify(data)
          : data && typeof data === "object" && "message" in (data as { message?: unknown })
            ? String((data as { message?: unknown }).message)
            : response.statusText;
      console.error("Error response (body already parsed as JSON):", errDetail);
      throw new Error(`Load conversation API error: ${response.status} ${response.statusText}. ${errDetail}`);
    }
    
    console.log("[API RESPONSE] /api/conversations/[id] (GET)", {
      status: 200,
      success: true,
      hasData: !!data,
    });
    
    return NextResponse.json({ success: true, data });
  } catch (error) {
    console.error("[API ERROR] /api/conversations/[id] (GET)", error);
    const errorMessage = error instanceof Error ? error.message : "Internal Server Error";
    console.log("[API RESPONSE] /api/conversations/[id] (GET)", {
      status: 500,
      error: errorMessage,
    });
    return NextResponse.json(
      { success: false, message: errorMessage },
      { status: 500 }
    );
  }
}

export async function PATCH(
  request: NextRequest,
  { params: paramsPromise }: { params: Promise<{ id: string }> }
) {
  const params = await paramsPromise;
  try {
    const jwtError = await requireJWT(request);
    if (jwtError) {
      return jwtError;
    }
    const jwtToken = await getJWTFromRequest(request);
    const body = await request.json();
    const conversationId = params.id;
    const loginId = body.loginId ?? body.login_id;
    if (!loginId || typeof loginId !== "string" || !String(loginId).trim()) {
      return NextResponse.json(
        { success: false, message: "loginId is required." },
        { status: 400 }
      );
    }
    const patchPayload: Record<string, unknown> = {
      login_id: String(loginId).trim(),
    };
    if (body.starred !== undefined) {
      patchPayload.starred = body.starred;
    }
    const renameTitle = body.name ?? body.title;
    if (renameTitle !== undefined && renameTitle !== null) {
      patchPayload.name = String(renameTitle).trim();
    }
    const toolId = body.toolId ?? body.tool_id;
    if (toolId) {
      patchPayload.tool_id = toolId;
    }
    const headers: HeadersInit = { 'Content-Type': 'application/json' };
    if (jwtToken) {
      headers['Authorization'] = `Bearer ${jwtToken}`;
    }
    const response = await fetch(
      `${API_BASE_URL}/conversations/${encodeURIComponent(conversationId)}`,
      {
        method: 'PATCH',
        headers,
        body: JSON.stringify(patchPayload),
      }
    );
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      return NextResponse.json(
        { success: false, message: data.message || response.statusText },
        { status: response.status }
      );
    }
    return NextResponse.json(data);
  } catch (error) {
    const errorMessage = error instanceof Error ? error.message : 'Internal Server Error';
    return NextResponse.json(
      { success: false, message: errorMessage },
      { status: 500 }
    );
  }
}

export async function DELETE(
  request: NextRequest,
  { params: paramsPromise }: { params: Promise<{ id: string }> }
) {
  const params = await paramsPromise;
  // Log incoming request at the start
  console.log("[API REQUEST] /api/conversations/[id] (DELETE)", {
    method: 'DELETE',
    url: request.url,
    conversationId: params.id,
    queryParams: Object.fromEntries(request.nextUrl.searchParams.entries()),
    headers: {
      'authorization': request.headers.get('authorization') ? 'Bearer ***' : null,
    },
  });

  try {
    // Validate JWT token
    const jwtError = await requireJWT(request);
    if (jwtError) {
      console.log("[API RESPONSE] /api/conversations/[id] (DELETE)", {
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
    const sessionId = searchParams.get('sessionId') || '00000000-0000-0000-0000-000000000000';

    // Build the request payload
    const conversation = {
      converse_id: conversationId,
      name: null,
      last_modified_time: null,
      login_id: loginId,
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
    console.log("[API REQUEST] /api/conversations/[id] (DELETE) -> backend", {
      method: 'POST',
      url: API_PATHS.deleteConversation,
      conversationId,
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
    console.log("[API RESPONSE] /api/conversations/[id] (DELETE) -> backend", {
      status: response.status,
      statusText: response.statusText,
      headers: Object.fromEntries(response.headers.entries()),
      ok: response.ok,
    });

    if (!response.ok) {
      const errorText = await response.text().catch(() => "");
      throw new Error(`Delete conversation API error: ${response.status} ${response.statusText}. ${errorText}`);
    }

    console.log("[API RESPONSE] /api/conversations/[id] (DELETE)", {
      status: 200,
      success: true,
    });

    return NextResponse.json({ success: true });
  } catch (error) {
    console.error("[API ERROR] /api/conversations/[id] (DELETE)", error);
    const errorMessage = error instanceof Error ? error.message : "Internal Server Error";
    console.log("[API RESPONSE] /api/conversations/[id] (DELETE)", {
      status: 500,
      error: errorMessage,
    });
    return NextResponse.json(
      { success: false, message: errorMessage },
      { status: 500 }
    );
  }
}

