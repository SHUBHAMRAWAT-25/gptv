/**
 * Shared pieces of the app/api routes that forward a request to the APEX backend.
 *
 * Each route still does its own checks (feature access, required fields) and
 * builds its own backend URL and body; these helpers only replace the code that
 * was copied into every route: the auth headers, and the fetch + reply.
 * Errors thrown here (network failure, a non-JSON reply) reach the route's own
 * try/catch, exactly as before.
 */
import { NextRequest, NextResponse } from "next/server";
import { getBackendProxyJwt } from "@/lib/server/backend-jwt";

export const HEAVY_TRAFFIC_MESSAGE =
  "We are currently experiencing heavy traffic. Please wait a moment and try again.";

/** Headers for a backend call: optional Content-Type plus the user's Bearer token when there is one. */
export async function backendAuthHeaders(req: NextRequest, contentType?: string): Promise<HeadersInit> {
  const jwtToken = await getBackendProxyJwt(req);
  const headers: HeadersInit = contentType ? { "Content-Type": contentType } : {};
  if (jwtToken) {
    headers["Authorization"] = `Bearer ${jwtToken}`;
  }
  return headers;
}

/**
 * Call the backend and return its JSON. On an error status, log the backend's
 * error under `tag` and answer with the heavy-traffic message and the same status.
 */
export async function forwardJson(url: string, init: RequestInit, tag: string): Promise<NextResponse> {
  const backendRes = await fetch(url, init);

  if (!backendRes.ok) {
    const errorData = await backendRes.json().catch(() => ({}));
    console.error(`[${tag}] Backend error:`, errorData);
    return NextResponse.json({ message: HEAVY_TRAFFIC_MESSAGE }, { status: backendRes.status });
  }

  const data = await backendRes.json();
  return NextResponse.json(data);
}

/**
 * Call the backend and return its JSON. On an error status, pass the backend's
 * own error body back with the same status (`fallback` only if that is empty).
 */
export async function forwardJsonOrError(
  url: string,
  init: RequestInit,
  fallback: Record<string, unknown>
): Promise<NextResponse> {
  const backendRes = await fetch(url, init);

  if (!backendRes.ok) {
    const errorData = await backendRes.json().catch(() => ({}));
    return NextResponse.json(errorData || fallback, { status: backendRes.status });
  }

  const data = await backendRes.json();
  return NextResponse.json(data);
}
