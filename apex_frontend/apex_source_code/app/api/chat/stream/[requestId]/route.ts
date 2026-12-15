import { NextRequest, NextResponse } from 'next/server';
import { getJWTFromRequest } from '@/lib/jwt-middleware';
import { resolveApexBackendBaseUrl } from '@/lib/backend-url';

export const dynamic = 'force-dynamic';
export const maxDuration = 600;

export async function GET(
  request: NextRequest,
  { params: paramsPromise }: { params: Promise<{ requestId: string }> }
) {
  const params = await paramsPromise;
  try {
    const rid = params.requestId;
    if (!rid) {
      console.error('[API ERROR] /api/chat/stream -> Missing requestId', { requestId: rid });
      return NextResponse.json({ success: false, message: 'Missing requestId' }, { status: 400 });
    }

    const jwtToken = await getJWTFromRequest(request);

    console.log('[API REQUEST] /api/chat/stream', {
      requestId: rid,
      hasAuth: !!jwtToken,
      url: request.url
    });

    // Pass query params (like last_index) to the backend
    const urlObj = new URL(request.url);
    const lastIndex = urlObj.searchParams.get('last_index') || '0';

    const base = resolveApexBackendBaseUrl();
    const streamUrl = `${base}/chat/stream/${encodeURIComponent(rid)}?last_index=${encodeURIComponent(lastIndex)}`;

    // DEBUG: Log backend URL resolution and environment
    console.log('[DEBUG] Backend URL resolution:', {
      baseUrl: base,
      fullStreamUrl: streamUrl,
      hasAuth: !!jwtToken,
      env: {
        NEXT_PUBLIC_BACKEND_URL: process.env.NEXT_PUBLIC_BACKEND_URL,
        NEXT_PUBLIC_API_BASE_URL: process.env.NEXT_PUBLIC_API_BASE_URL,
        GET_TOKEN_URL: process.env.GET_TOKEN_URL,
      }
    });

    const streamHeaders: Record<string, string> = {};
    if (jwtToken) {
      streamHeaders.Authorization = `Bearer ${jwtToken}`;
    }

    console.log('[API REQUEST] Backend streaming', {
      url: streamUrl,
      headers: { authorization: jwtToken ? 'Bearer ***' : 'MISSING_TOKEN' }
    });

    let sseRes;
    try {
      sseRes = await fetch(streamUrl, {
        method: 'GET',
        headers: streamHeaders,
        cache: 'no-store',
      });

      // DEBUG: Log streaming fetch response details
      console.log('[DEBUG] Streaming fetch response:', {
        status: sseRes.status,
        statusText: sseRes.statusText,
        headers: Object.fromEntries(sseRes.headers.entries()),
      });

      if (!sseRes.ok) {
        const errorText = await sseRes.text().catch(() => 'No error text');
        console.error('[DEBUG] Streaming fetch failed:', {
          status: sseRes.status,
          errorText,
          streamUrl,
        });
        throw new Error(`Streaming failed: ${sseRes.status} - ${errorText}`);
      }
    } catch (error) {
      console.error('[DEBUG] Streaming endpoint error:', error);
      return NextResponse.json(
        {
          success: false,
          message: 'Streaming service unavailable',
          errorDetails: {
            error: error instanceof Error ? error.message : String(error),
            streamUrl,
            timestamp: new Date().toISOString()
          }
        },
        { status: 503 }
      );
    }

    console.log('[API RESPONSE] Backend streaming status', {
      status: sseRes.status,
      hasBody: !!sseRes.body,
      requestId: rid
    });

    if (!sseRes.ok || !sseRes.body) {
      const errText = await sseRes.text().catch(() => '');
      console.error('[API ERROR] /api/chat/stream proxy failed', {
        status: sseRes.status,
        errorText: errText.slice(0, 1000),
        requestId: rid,
        streamUrl: streamUrl
      });
      return NextResponse.json(
        {
          success: false,
          message: `Chat stream failed: ${sseRes.status}`,
          errorDetails: {
            status: sseRes.status,
            errorText: errText.slice(0, 800),
            requestId: rid
          }
        },
        { status: 502 }
      );
    }

    console.log('[API RESPONSE] /api/chat/stream -> bridging SSE', {
      request_id: rid,
      status: 'success'
    });

    return new Response(sseRes.body, {
      headers: {
        'Content-Type': 'text/event-stream',
        'Cache-Control': 'no-cache, no-transform',
        'Connection': 'keep-alive',
        'X-Accel-Buffering': 'no',
      },
    });
  } catch (error) {
    console.error('[API ERROR] /api/chat/stream', {
      error: error instanceof Error ? error.message : String(error),
      stack: error instanceof Error ? error.stack : undefined,
      requestId: params.requestId
    });
    return NextResponse.json(
      {
        success: false,
        message: 'Internal Server Error',
        errorDetails: {
          errorType: error instanceof Error ? error.name : 'Unknown',
          requestId: params.requestId
        }
      },
      { status: 500 }
    );
  }
}
