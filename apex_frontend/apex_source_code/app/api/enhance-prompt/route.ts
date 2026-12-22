import { NextRequest, NextResponse } from 'next/server';
import { requireJWT, getJWTFromRequest } from '@/lib/auth/jwt-middleware';
import { resolveApexBackendBaseUrl } from '@/lib/api/backend-url';

export const dynamic = 'force-dynamic';
export const maxDuration = 90;

// Must match the start of REFUSAL_MESSAGE in apex_backend/code_generation_policy.py.
const CODE_POLICY_REFUSAL_PREFIX = 'Code generation is not permitted in this environment';

export async function POST(request: NextRequest) {
  try {
    const jwtError = await requireJWT(request);
    if (jwtError) return jwtError;

    const body = await request.json();
    const { text } = body as { text: string; sessionId?: string; loginId?: string };

    if (!text || !text.trim()) {
      return NextResponse.json({ success: false, message: 'No text provided' }, { status: 400 });
    }

    // One direct LLM call on the backend. It never goes through /chat, so a prompt
    // that mentions a presentation can no longer start a full PPT generation, and
    // enhancing never uses one of the user's in-progress chat slots.
    const jwt = await getJWTFromRequest(request);
    const headers: Record<string, string> = { 'Content-Type': 'application/json' };
    if (jwt) headers['Authorization'] = `Bearer ${jwt}`;

    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 80_000);
    let res: Response;
    try {
      res = await fetch(`${resolveApexBackendBaseUrl()}/conversations/enhance-prompt`, {
        method: 'POST',
        headers,
        body: JSON.stringify({ text: text.trim() }),
        cache: 'no-store',
        signal: controller.signal,
      });
    } finally {
      clearTimeout(timer);
    }

    if (!res.ok) {
      // Keep the user's text rather than showing an error for a convenience feature.
      return NextResponse.json({ success: true, enhanced: text });
    }
    const data = (await res.json().catch(() => ({}))) as { enhanced?: string; blocked?: boolean; message?: string };
    if (data.blocked) {
      return NextResponse.json({ success: false, blocked: true, enhanced: text, message: data.message || CODE_POLICY_REFUSAL_PREFIX });
    }
    const enhanced = (data.enhanced || '').trim() || text;
    return NextResponse.json({ success: true, enhanced });
  } catch (error) {
    console.error('[API ERROR] /api/enhance-prompt', error);
    return NextResponse.json({ success: false, message: 'Enhancement failed' }, { status: 500 });
  }
}
