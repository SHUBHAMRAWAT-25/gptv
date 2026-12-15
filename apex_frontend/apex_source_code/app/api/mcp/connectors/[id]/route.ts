import { NextRequest, NextResponse } from 'next/server';
import { proxyMcp, loginIdFrom } from '@/lib/server/mcp-proxy';

export const dynamic = 'force-dynamic';

/** DELETE ?loginId= → remove the connector. */
export async function DELETE(
  request: NextRequest,
  { params: paramsPromise }: { params: Promise<{ id: string }> },
) {
  const { id } = await paramsPromise;
  const loginId = loginIdFrom(request.nextUrl.searchParams.get('loginId'));
  if (!loginId) {
    return NextResponse.json({ success: false, error: 'loginId is required' }, { status: 400 });
  }
  return proxyMcp(
    request,
    `/mcp/connectors/${encodeURIComponent(id)}?login_id=${encodeURIComponent(loginId)}`,
    { method: 'DELETE' },
  );
}

/** PATCH { loginId, enabled } → turn the connector on/off in chat. */
export async function PATCH(
  request: NextRequest,
  { params: paramsPromise }: { params: Promise<{ id: string }> },
) {
  const { id } = await paramsPromise;
  const body = (await request.json().catch(() => ({}))) as Record<string, unknown>;
  const loginId = loginIdFrom(body.loginId);
  if (!loginId) {
    return NextResponse.json({ success: false, error: 'loginId is required' }, { status: 400 });
  }
  return proxyMcp(request, `/mcp/connectors/${encodeURIComponent(id)}`, {
    method: 'PATCH',
    body: { login_id: loginId, enabled: body.enabled !== false },
  });
}
