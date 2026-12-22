import { NextRequest, NextResponse } from 'next/server';
import { generateJWT } from '@/lib/auth/jwt';
import { jwtSubjectFromRequest } from '@/lib/server/jwt-subject';
 
// Force dynamic rendering since we use headers and session
export const dynamic = 'force-dynamic';
 
const SESSION_UUID_RE =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;
 
function sessionIdFromRequest(request: NextRequest): string | null {
  const fromHeader =
    request.headers.get('x-session-id') || request.headers.get('X-Session-Id');
  const fromQuery = request.nextUrl.searchParams.get('session_id');
  const raw = (fromHeader || fromQuery || '').trim();
  if (!raw || !SESSION_UUID_RE.test(raw)) {
    return null;
  }
  return raw;
}
 
/**
 * GET /api/jwt — server-signed JWT for the browser session.
 * Client must send the same session id as localStorage (`X-Session-Id` or `?session_id=`).
 * Returns: { success: true, token: string }
 */
export async function GET(request: NextRequest) {
  // Log incoming request at the start
  console.log("[API REQUEST] /api/jwt", {
    method: 'GET',
    url: request.url,
  });
 
  try {
    const sessionId = sessionIdFromRequest(request);
    if (!sessionId) {
      return NextResponse.json(
        {
          success: false,
          message:
            'Missing or invalid session id. Send header X-Session-Id (UUID) matching the app session.',
        },
        { status: 400 }
      );
    }
 
    const token = await generateJWT(sessionId, {}, await jwtSubjectFromRequest(request));
   
    const result = {
      success: true,
      token
    };
 
    // Log response (without exposing full token)
    console.log("[API RESPONSE] /api/jwt", {
      status: 200,
      success: result.success,
      token: token ? `${token.substring(0, 20)}...` : null,
    });
   
    return NextResponse.json(result);
  } catch (error) {
    console.error("[API ERROR] /api/jwt", error);
    const errorMessage = error instanceof Error ? error.message : "Internal Server Error";
    console.log("[API RESPONSE] /api/jwt", {
      status: 500,
      error: errorMessage,
    });
    return NextResponse.json(
      { success: false, message: errorMessage },
      { status: 500 }
    );
  }
}
 
 
