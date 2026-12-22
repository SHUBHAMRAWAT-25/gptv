import { NextRequest, NextResponse } from 'next/server';
import { wrapApiCall } from '@/lib/api/api-wrapper';

/**
 * Get welcome message from backend.
 * This API is now wrapped through Next.js to ensure consistent network access
 * across all environments. Previously, it made direct calls to the backend,
 * which caused issues when deployed to production where the backend port
 * may not be accessible from all networks.
 */
export async function GET(request: NextRequest) {
  // Use the wrapper utility for consistent API handling
  // This ensures the request goes through Next.js instead of direct backend access
  return wrapApiCall(request, `${process.env.NEXT_PUBLIC_API_BASE_URL}/api/v1/welcome`, {
    method: 'GET',
    requireAuth: false, // Welcome API doesn't require authentication
  });
}