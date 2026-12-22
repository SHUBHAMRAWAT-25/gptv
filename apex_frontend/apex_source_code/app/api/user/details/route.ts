import { NextRequest, NextResponse } from 'next/server';

// Mark this route as dynamic to prevent static generation
export const dynamic = 'force-dynamic';
import { getProxyUserForRequest } from '@/lib/config/app-security-config';

/**
 * API route to get user details including display name
 * This endpoint retrieves the login ID and can be extended to fetch additional user details
 * from the backend or other sources in the future.
 */
export async function GET(request: NextRequest) {
  try {
    // Get the login ID from WFA header
    const loginId = getProxyUserForRequest(request);

    // In development, use environment variable or default
    const devFallback = (process.env.NEXT_PUBLIC_IDAM_DEV_LOGIN || '').toString().trim();
    const userId = loginId || devFallback || process.env.NEXT_PUBLIC_IDAM_FALLBACK_USER || 'testuser';

    // Log request
    console.log("[API REQUEST] /api/user/details", {
      method: 'GET',
      userId,
    });

    // Prepare response with user details
    const result = {
      success: true,
      user: {
        loginId: userId,
        displayName: getDisplayNameFromLoginId(userId),
        avatar: getAvatarFromLoginId(userId),
      },
    };

    // Log response
    console.log("[API RESPONSE] /api/user/details", result);

    return NextResponse.json(result);
  } catch (error) {
    console.error("Error getting user details:", error);
    return NextResponse.json({
      success: false,
      user: {
        loginId: "User",
        displayName: "User",
        avatar: "?",
      }
    });
  }
}

/**
 * Helper function to generate a display name from login ID
 * This can be customized based on your naming conventions
 */
function getDisplayNameFromLoginId(loginId: string): string {
  if (!loginId || loginId === 'other' || loginId === 'User') {
    return 'User';
  }

  // Split by common delimiters and capitalize each part
  const parts = (loginId || '').split(/[_.\-]+/);
  const capitalizedParts = parts.map(part =>
    part.charAt(0).toUpperCase() + part.slice(1).toLowerCase()
  );

  return capitalizedParts.join(' ');
}

/**
 * Helper function to generate avatar initial from login ID
 */
function getAvatarFromLoginId(loginId: string): string {
  if (!loginId || loginId === 'other' || loginId === 'User') {
    return '?';
  }

  // Use first character of the login ID
  return (loginId || '?').charAt(0).toUpperCase();
}