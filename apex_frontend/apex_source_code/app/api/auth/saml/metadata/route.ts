import { createSp } from "@/lib/auth/saml";
import { NextRequest } from "next/server";

export const dynamic = "force-dynamic";
export const runtime = "nodejs";

export async function GET(req: NextRequest) {
  try {
    const metadata = createSp(req.nextUrl.origin).getMetadata();
    return new Response(metadata, {
      headers: { "Content-Type": "application/xml" },
    });
  } catch (err) {
    console.error("SAML metadata error:", err);
    return new Response(`SAML Error: ${(err as Error).message}`, { status: 500 });
  }
}
