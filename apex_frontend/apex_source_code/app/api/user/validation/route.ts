import { NextRequest, NextResponse } from 'next/server';
import {
  fetchIdamValidationJson,
  resolveIdamInputString,
} from '@/lib/server/idam-validation-server';

// Force dynamic rendering since we use headers
export const dynamic = 'force-dynamic';

/**
 * Proxy to IDAM FastAPI POST /validation/.
 * GET: uses X-Proxy-Remote-User (or dev cookie / NEXT_PUBLIC_IDAM_DEV_LOGIN) for input_string.
 * POST: same, but body.input_string overrides when present (test page / tools).
 */
async function proxyToIdam(
  request: NextRequest,
  inputStringOverride: string | null
) {
  const loginId =
    request.headers.get('x-proxy-remote-user') ||
    request.headers.get('X-Proxy-Remote-User') ||
    null;
  const devFallback = (process.env.NEXT_PUBLIC_IDAM_DEV_LOGIN || '').trim();

  // Use the loginId directly if available from headers (WFA or LDAP)
  // This ensures IDAM validation uses the correct authenticated user
  const inputString = loginId || resolveIdamInputString(request, inputStringOverride);

  // Debug logging to help diagnose why x-proxy-remote-user is null
  if (!loginId) {
    console.log('[API REQUEST] /api/user/validation - DEBUG - x-proxy-remote-user is null', {
      method: request.method,
      'x-proxy-remote-user': loginId,
      'X-Proxy-Remote-User': request.headers.get('X-Proxy-Remote-User'),
      devFallback,
      inputString,
      'apex_ldap_session': request.cookies.get('apex_ldap_session')?.value || 'none'
    });
  }

  try {
    console.log('[API REQUEST] /api/user/validation', {
      method: request.method,
      headers: {
        'x-proxy-remote-user':
          request.headers.get('x-proxy-remote-user') ||
          request.headers.get('X-Proxy-Remote-User') ||
          null,
      },
      inputString: inputString.slice(0, 200),
    });

    const r = await fetchIdamValidationJson(inputString);

    if (r.ok === false) {
      return NextResponse.json(
        {
          success: false,
          data: null,
          error: `IDAM HTTP ${r.status}`,
          detail: r.body.slice(0, 2000),
        },
        { status: r.status }
      );
    }

    if (r.skipped === true) {
      return NextResponse.json({
        success: true,
        data: {
          skipped: true,
          message: 'IDAM not configured (set NEXT_PUBLIC_API_BASE_URL_IDAM)',
        },
      });
    }

    return NextResponse.json({
      success: true,
      data: (r as { ok: true; skipped: false; data: unknown }).data,
    });
  } catch (error) {
    console.error('Error getting user login ID:', error);
    // IDAM cannot be reached. Feature checks treat `skipped` as "universal features only"
    // (NSE GPT and Document Parser), matching the "IDAM not configured" path.
    if (inputString) {
      return NextResponse.json({
        success: true,
        data: {
          skipped: true,
          message: 'IDAM is unavailable. Only NSE GPT and Document Parser are available.',
          // message: 'IDAM is unavailable. Signed-in users keep access to the full app.',
        },
      });
    }
    return NextResponse.json({
      success: false,
      loginId: loginId || devFallback || null,
    });
  }
}

export async function GET(request: NextRequest) {
  return proxyToIdam(request, null);
}

export async function POST(request: NextRequest) {
  let inputStringOverride: string | null = null;
  try {
    const body = (await request.json()) as { input_string?: unknown };
    if (typeof body.input_string === 'string') {
      inputStringOverride = body.input_string;
    }
  } catch {
    // no JSON body — fall back to headers only
  }
  return proxyToIdam(request, inputStringOverride);
}
