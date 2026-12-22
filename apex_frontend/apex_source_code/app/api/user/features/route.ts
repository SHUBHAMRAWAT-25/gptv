import { NextRequest, NextResponse } from 'next/server';
import { getProxyUserForRequest } from '@/lib/config/app-security-config';
import { wrapApiCall } from '@/lib/api/api-wrapper';

// Force dynamic rendering since we use headers
export const dynamic = 'force-dynamic';

/**
 * Proxy to IDAM FastAPI GET /features/.
 * Returns accessible features for the current user based on AUM_FEATURE_OPTIONS.
 *
 * This API is now wrapped through Next.js to ensure consistent network access
 * across all environments. Previously, it made direct calls to the backend,
 * which caused issues when deployed to production where the backend port
 * may not be accessible from all networks.
 */
export async function GET(request: NextRequest) {
  const loginId = getProxyUserForRequest(request);
  const devFallback = (process.env.NEXT_PUBLIC_IDAM_DEV_LOGIN || '').trim();
  const userId = loginId || devFallback || process.env.NEXT_PUBLIC_IDAM_FALLBACK_USER || 'testuser';

  const idamBase = (process.env.NEXT_PUBLIC_API_BASE_URL_IDAM || '').trim();
  
  if (!idamBase) {
    // IDAM not configured, return empty features
    return NextResponse.json({
      success: true,
      data: { features: [] },
    });
  }

  // Use the wrapper utility for consistent API handling
  // This ensures the request goes through Next.js instead of direct backend access
  return wrapApiCall(request, `${idamBase.replace(/\/$/, "")}/features/`, {
    method: 'GET',
    queryParams: { userid: userId },
    requireAuth: false, // IDAM features API doesn't require JWT
  });
}