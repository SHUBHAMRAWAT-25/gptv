import { isSsoLoginEnabled } from "@/ldap/config";
import { safeNextPath } from "@/ldap/paths";
import { createIdp, createSp } from "@/lib/auth/saml";
import { NextRequest, NextResponse } from "next/server";

export const dynamic = "force-dynamic";
export const runtime = "nodejs";

export async function GET(req: NextRequest) {
  if (!isSsoLoginEnabled()) {
    const url = new URL("/login", req.nextUrl.origin);
    url.searchParams.set("error", "sso_disabled");
    return NextResponse.redirect(url);
  }

  try {
    const nextPath = safeNextPath(req.nextUrl.searchParams.get("next"));
    const sp = createSp(req.nextUrl.origin);
    const idp = createIdp();
    const result = sp.createLoginRequest(idp, "redirect", {
      relayState: nextPath,
    });
    const redirectUrl = result.context?.toString();

    if (!redirectUrl) {
      return new Response("Missing redirect URL", { status: 500 });
    }

    return new Response(null, {
      status: 302,
      headers: { Location: redirectUrl },
    });
  } catch (err) {
    console.error("SAML login error:", err);
    return new Response(`SAML Error: ${(err as Error).message}`, {
      status: 500,
    });
  }
}
