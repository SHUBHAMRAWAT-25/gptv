import { NextResponse } from 'next/server';
import type { NextRequest } from 'next/server';
import { apiRateLimiter, chatRateLimiter, isHighTrafficResponse, createRateLimiter } from '@/lib/api/traffic-control';
import { getRateLimitConfigForRoute } from '@/lib/config/traffic-control-config';
import { getLdapUserFromRequest, applyLdapIdentityHeaders } from "@/ldap/session";

const MAX_UPLOAD_SIZE = 500 * 1024 * 1024; // 500MB - match backend's MAX_UPLOAD_BYTES

/**
 * Next.js 16 proxy (formerly middleware): sets the LDAP identity header, upload size limit.
 */
export async function proxy(request: NextRequest) {
  const path = request.nextUrl.pathname;

  // Check for LDAP session and set identity headers
  const ldapUser = await getLdapUserFromRequest(request);
  if (ldapUser) {
    // Pass the signed-in LDAP user to API routes (IDAM validation reads x-proxy-remote-user).
    // Headers are set on a copy: the incoming request's headers are read-only here.
    const headers = new Headers(request.headers);
    applyLdapIdentityHeaders(headers, ldapUser);
    headers.set('x-proxy-remote-user', ldapUser.username);
    headers.set('X-Proxy-Remote-User', ldapUser.username);
    return NextResponse.next({
      request: {
        headers,
      },
    });
  }

  // Handle file uploads with increased size limit
  if (request.method === 'POST' && (path === '/api/upload' || path === '/infra/uploadfile' || path === '/api/upload/' || path === '/infra/uploadfile/')) {
    const contentLength = request.headers.get('content-length');
    if (contentLength && parseInt(contentLength) > MAX_UPLOAD_SIZE) {
      return new NextResponse(
        JSON.stringify({
          success: false,
          error_code: 'FILE_TOO_LARGE',
          message: 'File size exceeds maximum allowed size of 500MB. Please upload a smaller file.',
        }),
        {
          status: 413,
          headers: {
            'Content-Type': 'application/json',
          },
        }
      );
    }
  }

  // Skip rate limiting for health checks and static files
  if (path.startsWith('/api/health') ||
      path.startsWith('/_next') ||
      path.startsWith('/favicon.ico') ||
      path.startsWith('/static')) {
    return NextResponse.next();
  }

  // Extract client IP
  const ip = request.headers.get('x-forwarded-for') ||
             request.headers.get('x-real-ip') ||
             request.headers.get('cf-connecting-ip') ||
             'unknown';

  // Get rate limit configuration for this route
  const rateLimitConfig = getRateLimitConfigForRoute(path);

  // Create rate limiter for this route type
  let rateLimiter;
  if (path.startsWith('/api/chat')) {
    rateLimiter = chatRateLimiter;
  } else {
    rateLimiter = apiRateLimiter;
  }

  // Apply rate limiting
  // if (rateLimiter.isRateLimited(ip)) {
  //   const info = rateLimiter.getRateLimitInfo(ip);
  //
  //   return new NextResponse(
  //     JSON.stringify({
  //       success: false,
  //       message: rateLimitConfig.message,
  //       retryAfter: Math.ceil(rateLimitConfig.windowMs / 1000)
  //     }),
  //     {
  //       status: rateLimitConfig.statusCode,
  //       headers: {
  //         'Content-Type': 'application/json',
  //         'Retry-After': Math.ceil(rateLimitConfig.windowMs / 1000).toString(),
  //         'X-RateLimit-Limit': rateLimitConfig.maxRequests.toString(),
  //         'X-RateLimit-Remaining': '0',
  //         'X-RateLimit-Reset': info?.reset ? Math.ceil(info.reset / 1000).toString() : '0'
  //       }
  //     }
  //   );
  // }

  // Add rate limit headers to successful responses
  // const response = NextResponse.next();
  //
  // const info = rateLimiter.getRateLimitInfo(ip);
  // if (info) {
  //   response.headers.set('X-RateLimit-Limit', rateLimitConfig.maxRequests.toString());
  //   response.headers.set('X-RateLimit-Remaining', info.remaining.toString());
  //   if (info.reset > 0) {
  //     response.headers.set('X-RateLimit-Reset', Math.ceil(info.reset / 1000).toString());
  //   }
  // }
  //
  // return response;

  return NextResponse.next();
}

/**
 * Middleware configuration
 */
export const config = {
  matcher: [
    /*
     * Match all request paths except for the ones starting with:
     * - _next/static (static files)
     * - _next/image (image optimization files)
     * - favicon.ico (favicon file)
     * - health check endpoints
     */
    '/((?!_next/static|_next/image|favicon.ico|api/health).*)',
  ],
};