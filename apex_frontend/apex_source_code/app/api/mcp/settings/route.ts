import { NextRequest, NextResponse } from 'next/server';
import { proxyMcp, loginIdFrom } from '@/lib/server/mcp-proxy';

export const dynamic = 'force-dynamic';

/** GET ?loginId= → { mcp_enabled } */
export async function GET(request: NextRequest) {
  const loginId = loginIdFrom(request.nextUrl.searchParams.get('loginId'));
  if (!loginId) {
    return NextResponse.json({ success: false, error: 'loginId is required' }, { status: 400 });
  }
  return proxyMcp(request, `/mcp/settings?login_id=${encodeURIComponent(loginId)}`, { method: 'GET' });
}

/** PUT { loginId, enabled } → master switch for MCP connectors in this user's chat. */
export async function PUT(request: NextRequest) {
  const body = (await request.json().catch(() => ({}))) as Record<string, unknown>;
  const loginId = loginIdFrom(body.loginId);
  if (!loginId) {
    return NextResponse.json({ success: false, error: 'loginId is required' }, { status: 400 });
  }
  return proxyMcp(request, '/mcp/settings', {
    method: 'PUT',
    body: { login_id: loginId, enabled: body.enabled !== false },
  });
}
