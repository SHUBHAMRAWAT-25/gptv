import { NextRequest, NextResponse } from 'next/server';
import { getJWTFromRequest } from '@/lib/jwt-middleware';
import { resolveApexBackendBaseUrl } from '@/lib/backend-url';

export const dynamic = 'force-dynamic';

export async function GET(
  request: NextRequest,
  { params: paramsPromise }: { params: Promise<{ requestId: string }> }
) {
  const params = await paramsPromise;
  try {
    const rid = params.requestId;
    if (!rid) {
      return NextResponse.json({ success: false, message: 'Missing requestId' }, { status: 400 });
    }

    const jwtToken = await getJWTFromRequest(request);
    
    // Pass query params (like last_index) to the backend
    const urlObj = new URL(request.url);
    const lastIndex = urlObj.searchParams.get('last_index') || '0';

    const base = resolveApexBackendBaseUrl();
    const pollUrl = `${base}/chat/result/${encodeURIComponent(rid)}?last_index=${encodeURIComponent(lastIndex)}`;
    
    const headers: Record<string, string> = {
      'Cache-Control': 'no-store',
    };
    
    if (jwtToken) {
      headers.Authorization = `Bearer ${jwtToken}`;
    }

    const pollRes = await fetch(pollUrl, {
      method: 'GET',
      headers,
      cache: 'no-store',
    });

    if (!pollRes.ok) {
      const errText = await pollRes.text().catch(() => '');
      console.error('[API RESPONSE] /api/chat/result proxy failed', pollRes.status, errText.slice(0, 500));
      return NextResponse.json(
        {
          success: false,
          message: `Chat poll failed: ${pollRes.status}`,
        },
        { status: pollRes.status >= 400 ? pollRes.status : 502 }
      );
    }

    const data = await pollRes.json();
    return NextResponse.json(data);
    
  } catch (error) {
    console.error('[API ERROR] /api/chat/result', error);
    return NextResponse.json(
      { success: false, message: 'Internal Server Error' },
      { status: 500 }
    );
  }
}
