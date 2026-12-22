import { NextRequest, NextResponse } from "next/server";

import { resolveApexBackendBaseUrl } from "@/lib/api/backend-url";
import { getJWTFromRequest } from "@/lib/auth/jwt-middleware";
import { createUserFriendlyErrorResponse, sanitizeErrorForUser, logErrorForDebugging } from "@/lib/api/error-handler";

const API_BASE = resolveApexBackendBaseUrl();

/**
 * Proxy artifact downloads so the browser can use same-origin /api/artifacts/:id
 * (avoids CORS issues when the UI is on another host than the Python API).
 * Does not require JWT here: download id is an opaque capability token from chat SSE;
 * Python GET /artifacts/* is exempt from Bearer (see apex_backend auth middleware).
 * Forwards Authorization when present for deployments that disable artifact exempt.
 */
export async function GET(
  request: NextRequest,
  { params: paramsPromise }: { params: Promise<{ id: string }> }
) {
  const params = await paramsPromise;
  const id = params.id;
  if (!id) {
    return NextResponse.json({ error: "Missing id" }, { status: 400 });
  }

  const jwtToken = await getJWTFromRequest(request);
  const url = `${API_BASE}/artifacts/${encodeURIComponent(id)}`;
  const res = await fetch(url, {
    method: "GET",
    cache: "no-store",
    headers: jwtToken ? { Authorization: `Bearer ${jwtToken}` } : {},
  });
  if (!res.ok) {
    const errText = await res.text().catch(() => "");
    const errorDetails = `Artifact API error: ${res.status} ${res.statusText}. ${errText.slice(0, 500)}`;
    
    // Log the full error for developers
    logErrorForDebugging(new Error(errorDetails), "GET /api/artifacts/[id]");
    
    // Return user-friendly message, but include technical details in headers
    return createUserFriendlyErrorResponse(
      sanitizeErrorForUser(errText),
      res.status === 404 ? 404 : res.status === 401 ? 401 : 502,
      errorDetails
    );
  }

  const buf = await res.arrayBuffer();
  const headers = new Headers();
  const ct = res.headers.get("content-type");
  const cd = res.headers.get("content-disposition");
  if (ct) headers.set("Content-Type", ct);
  if (cd) headers.set("Content-Disposition", cd);
  headers.set("Cache-Control", "private, no-store");
  headers.set("X-Content-Type-Options", "nosniff");

  return new NextResponse(buf, { headers });
}
