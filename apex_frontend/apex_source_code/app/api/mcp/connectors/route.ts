import { NextRequest, NextResponse } from 'next/server';
import { proxyMcp, loginIdFrom } from '@/lib/server/mcp-proxy';

export const dynamic = 'force-dynamic';

/** GET ?loginId= → the user's MCP connectors. */
export async function GET(request: NextRequest) {
  const loginId = loginIdFrom(request.nextUrl.searchParams.get('loginId'));
  if (!loginId) {
    return NextResponse.json({ success: false, error: 'loginId is required' }, { status: 400 });
  }
  return proxyMcp(request, `/mcp/connectors?login_id=${encodeURIComponent(loginId)}`, { method: 'GET' });
}

/** POST { loginId, name, url, token? } → connect, discover tools, save. */
export async function POST(request: NextRequest) {
  const body = (await request.json().catch(() => ({}))) as Record<string, unknown>;
  const loginId = loginIdFrom(body.loginId);
  if (!loginId) {
    return NextResponse.json({ success: false, error: 'loginId is required' }, { status: 400 });
  }
  return proxyMcp(request, '/mcp/connectors', {
    method: 'POST',
    body: {
      login_id: loginId,
      name: typeof body.name === 'string' ? body.name : '',
      url: typeof body.url === 'string' ? body.url : '',
      token: typeof body.token === 'string' && body.token ? body.token : undefined,
    },
  });
}
