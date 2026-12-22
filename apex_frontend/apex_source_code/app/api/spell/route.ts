import { NextRequest, NextResponse } from "next/server";

import { API_PATHS } from "@/lib/config/constants";
import { getJWTFromRequest, requireJWT } from "@/lib/auth/jwt-middleware";

export const dynamic = "force-dynamic";

/**
 * Forwards a single chat-composer token to the Python SymSpell endpoint.
 * Body: { word: string }
 */
export async function POST(request: NextRequest) {
  const jwtError = await requireJWT(request);
  if (jwtError) return jwtError;

  let word = "";
  try {
    const body = (await request.json()) as { word?: string };
    word = (body.word || "").trim();
  } catch {
    return NextResponse.json({ suggestions: [], accept: null }, { status: 400 });
  }

  if (!word || word.length > 40) {
    return NextResponse.json({ suggestions: [], accept: null });
  }

  const headers: HeadersInit = { "Content-Type": "application/json" };
  const jwtToken = await getJWTFromRequest(request);
  if (jwtToken) headers.Authorization = `Bearer ${jwtToken}`;

  try {
    const res = await fetch(API_PATHS.spell, {
      method: "POST",
      headers,
      body: JSON.stringify({ word }),
    });
    const data = await res.json().catch(() => ({ suggestions: [], accept: null }));
    return NextResponse.json(data, { status: res.ok ? 200 : res.status });
  } catch {
    return NextResponse.json({ suggestions: [], accept: null }, { status: 502 });
  }
}
