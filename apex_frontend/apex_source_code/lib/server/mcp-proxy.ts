import { NextRequest, NextResponse } from 'next/server';
import { resolveApexBackendBaseUrl } from '@/lib/api/backend-url';
import { requireJWT, getJWTFromRequest } from '@/lib/auth/jwt-middleware';

const API_BASE_URL = resolveApexBackendBaseUrl();

/**
 * Forward an MCP-connector request to the Apex backend with the user's JWT.
 * Backend error bodies ({ success: false, error }) are passed through with their status.
 */
export async function proxyMcp(
  request: NextRequest,
  backendPath: string,
  init: { method: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE'; body?: unknown },
): Promise<NextResponse> {
  const authResponse = await requireJWT(request);
  if (authResponse) {
    return authResponse;
  }
  const jwtToken = await getJWTFromRequest(request);
  const headers: Record<string, string> = { 'Content-Type': 'application/json' };
  if (jwtToken) {
    headers.Authorization = `Bearer ${jwtToken}`;
  }
  try {
    const res = await fetch(`${API_BASE_URL}${backendPath}`, {
      method: init.method,
      headers,
      body: init.body === undefined ? undefined : JSON.stringify(init.body),
      cache: 'no-store',
    });
    const data = await res.json().catch(() => ({ success: false, error: `Backend returned ${res.status}` }));
    return NextResponse.json(data, { status: res.status });
  } catch (error) {
    console.warn('[MCP Proxy] backend unreachable', backendPath, error);
    return NextResponse.json({ success: false, error: 'The server could not be reached.' }, { status: 502 });
  }
}

export function loginIdFrom(value: unknown): string {
  return typeof value === 'string' ? value.trim().slice(0, 200) : '';
}
