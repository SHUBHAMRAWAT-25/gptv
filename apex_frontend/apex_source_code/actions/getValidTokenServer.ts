'use server';

import { generateToken } from '@/lib/services/tokenServiceClient';
import { cookies } from 'next/headers';

const GAAT3 = '___ga_at3';

export async function getValidTokenServer(token: string): Promise<string | null> {
  // First try to get token from the provided parameter
  let authToken: string | null | undefined = token;

  // If no token provided, try to get from HTTP-only cookie
  if (!authToken) {
    authToken = await generateToken();
  }

  // Validate token
  if (!authToken || authToken === "undefined" || authToken === "null") {
    // Clear invalid token cookie
    const cookieStore = await cookies();
    await cookieStore.delete("_ga_1C8F9J2Q4A");
    return null;
  }

  return authToken;
}
