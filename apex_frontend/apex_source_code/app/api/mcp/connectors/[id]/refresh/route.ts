import { NextRequest, NextResponse } from 'next/server';
import { proxyMcp, loginIdFrom } from '@/lib/server/mcp-proxy';

export const dynamic = 'force-dynamic';

/** POST { loginId } → reconnect and re-read the connector's tools. */
export async function POST(
  request: NextRequest,
  { params: paramsPromise }: { params: Promise<{ id: string }> },
) {
  const { id } = await paramsPromise;
  const body = (await request.json().catch(() => ({}))) as Record<string, unknown>;
  const loginId = loginIdFrom(body.loginId);
  if (!loginId) {
    return NextResponse.json({ success: false, error: 'loginId is required' }, { status: 400 });
  }
  return proxyMcp(request, `/mcp/connectors/${encodeURIComponent(id)}/refresh`, {
    method: 'POST',
    body: { login_id: loginId },
  });
}
