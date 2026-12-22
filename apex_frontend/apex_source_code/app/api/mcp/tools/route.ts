import { NextRequest, NextResponse } from 'next/server';
import { resolveApexBackendBaseUrl } from '@/lib/api/backend-url';
import { requireJWT, getJWTFromRequest } from '@/lib/auth/jwt-middleware';

export const dynamic = 'force-dynamic';

const API_BASE_URL = resolveApexBackendBaseUrl();

/** Proxy for GET /mcp/tools: the NSE MCP connector's tools and how fresh their data is. */
export async function GET(request: NextRequest) {
  const authResponse = await requireJWT(request);
  if (authResponse) {
    return authResponse;
  }
  const jwtToken = await getJWTFromRequest(request);

  try {
    const headers: Record<string, string> = { 'Content-Type': 'application/json' };
    if (jwtToken) {
      headers.Authorization = `Bearer ${jwtToken}`;
    }
    const response = await fetch(`${API_BASE_URL}/mcp/tools`, {
      method: 'GET',
      headers,
      cache: 'no-store',
    });
    if (!response.ok) {
      return NextResponse.json(
        { success: false, server: 'error', tools: [], error: `Backend returned ${response.status}` },
        { status: 200 },
      );
    }
    return NextResponse.json(await response.json());
  } catch (error) {
    console.warn('[MCP Tools Proxy] backend unreachable', error);
    return NextResponse.json(
      { success: false, server: 'error', tools: [], error: 'Backend unreachable' },
      { status: 200 },
    );
  }
}
