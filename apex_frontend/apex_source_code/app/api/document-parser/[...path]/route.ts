/**
 * Document Parser proxy: browser -> this route (JWT check) -> APEX backend /document-parser/* -> OCR service.
 * Only the paths below are forwarded; the backend's status codes and bodies are passed through.
 */
import { NextRequest, NextResponse } from "next/server";
import { resolveApexBackendBaseUrl } from "@/lib/api/backend-url";
import { requireJWT, getJWTFromRequest } from "@/lib/auth/jwt-middleware";

export const dynamic = "force-dynamic";
export const maxDuration = 300;

const API_BASE_URL = resolveApexBackendBaseUrl();

const JOB = "[A-Za-z0-9]{1,64}";
const GET_PATHS = [
  /^limits$/,
  new RegExp(`^jobs/${JOB}$`),
  new RegExp(`^jobs/${JOB}/result$`),
  new RegExp(`^jobs/${JOB}/document/(md|html|txt|json)$`),
  new RegExp(`^jobs/${JOB}/pages/\\d{1,5}/image$`),
];
const PASS_HEADERS = ["content-type", "content-disposition", "x-highlighted-lines", "x-cited-lines"];

type Ctx = { params: Promise<{ path?: string[] }> };

async function forward(request: NextRequest, sub: string, init: RequestInit): Promise<NextResponse> {
  const jwtToken = await getJWTFromRequest(request);
  const headers = new Headers(init.headers);
  if (jwtToken) headers.set("Authorization", `Bearer ${jwtToken}`);
  const loginId = request.headers.get("x-login-id");
  if (loginId) headers.set("X-Login-Id", loginId.slice(0, 128));

  const url = `${API_BASE_URL}/document-parser/${sub}${request.nextUrl.search}`;
  try {
    const res = await fetch(url, { ...init, headers, cache: "no-store" });
    const out = new Headers();
    for (const name of PASS_HEADERS) {
      const v = res.headers.get(name);
      if (v) out.set(name, v);
    }
    return new NextResponse(await res.arrayBuffer(), { status: res.status, headers: out });
  } catch (error) {
    console.warn("[Document parser proxy] backend unreachable", error);
    return NextResponse.json({ detail: "The server could not be reached. Please try again." }, { status: 502 });
  }
}

export async function GET(request: NextRequest, { params }: Ctx) {
  const authResponse = await requireJWT(request);
  if (authResponse) return authResponse;
  const sub = ((await params).path || []).join("/");
  if (!GET_PATHS.some((re) => re.test(sub))) {
    return NextResponse.json({ detail: "Not found" }, { status: 404 });
  }
  return forward(request, sub, { method: "GET" });
}

export async function POST(request: NextRequest, { params }: Ctx) {
  const authResponse = await requireJWT(request);
  if (authResponse) return authResponse;
  const sub = ((await params).path || []).join("/");
  if (sub !== "process") {
    return NextResponse.json({ detail: "Not found" }, { status: 404 });
  }
  const contentType = request.headers.get("content-type") || "";
  if (!contentType.startsWith("multipart/form-data") && !contentType.startsWith("application/json")) {
    return NextResponse.json(
      { detail: "send multipart/form-data (file upload) or application/json (Base64)" },
      { status: 400 }
    );
  }
  const body = await request.arrayBuffer();
  return forward(request, sub, { method: "POST", body, headers: { "Content-Type": contentType } });
}
