import { X509Certificate } from "crypto";
import { NextResponse } from "next/server";
import { isSsoLoginEnabled } from "@/ldap/config";
import { safeNextPath } from "@/ldap/paths";
import {
  applyLdapSessionCookie,
  createLdapSessionToken,
} from "@/ldap/session";
import { applySamlLogoutCookies } from "@/lib/auth/saml-cookies";
import { createIdp, createSp, responseSigningFingerprint, samlBaseUrl } from "@/lib/auth/saml";
import { ldapUserFromSaml } from "@/lib/auth/saml-user";

export const dynamic = "force-dynamic";
export const runtime = "nodejs";

function normalizeFingerprint(value: string): string {
  return value.replace(/[^a-fA-F0-9]/g, "").toUpperCase();
}

function certificateBodies(samlResponse: FormDataEntryValue | undefined) {
  if (typeof samlResponse !== "string" || samlResponse.length === 0) {
    return [];
  }

  const xml = Buffer.from(samlResponse, "base64").toString("utf8");
  return [
    ...new Set(
      [...xml.matchAll(/<(?:[\w.-]+:)?X509Certificate>([^<]+)<\/(?:[\w.-]+:)?X509Certificate>/g)].map(
        (match) => match[1].replace(/\s/g, "")
      )
    ),
  ];
}

function trustedResponseCertificates(samlResponse: FormDataEntryValue | undefined) {
  const expected = normalizeFingerprint(responseSigningFingerprint());
  return certificateBodies(samlResponse).filter((body) => {
    try {
      const fingerprint = new X509Certificate(Buffer.from(body, "base64")).fingerprint256;
      return normalizeFingerprint(fingerprint) === expected;
    } catch {
      return false;
    }
  });
}

function describedCertificates(samlResponse: FormDataEntryValue | undefined) {
  return certificateBodies(samlResponse).map((body) => {
    try {
      const certificate = new X509Certificate(Buffer.from(body, "base64"));
      return { subject: certificate.subject, fingerprint: certificate.fingerprint256 };
    } catch {
      return { subject: "unreadable", fingerprint: body.slice(0, 16) };
    }
  });
}

function appOrigin(requestUrl: string): string {
  try {
    return new URL(requestUrl).origin;
  } catch {
    return samlBaseUrl().replace(/\/$/, "");
  }
}

function loginRedirect(requestUrl: string, error?: string, nextPath?: string) {
  const url = new URL("/login", appOrigin(requestUrl));
  if (error) url.searchParams.set("error", error);
  if (nextPath && nextPath !== "/") url.searchParams.set("next", nextPath);
  // 303 forces the browser to GET the next page. The default 307 would
  // replay Azure's form POST onto the app and Next.js throws Invalid URL.
  return NextResponse.redirect(url, 303);
}

export async function POST(req: Request) {
  if (!isSsoLoginEnabled()) {
    return loginRedirect(req.url, "sso_disabled");
  }

  const origin = appOrigin(req.url);
  const body: Record<string, FormDataEntryValue> = {};
  let originalSamlResponse: FormDataEntryValue | undefined;

  try {
    const formData = await req.formData();
    formData.forEach((value, key) => {
      body[key] = value;
    });
    originalSamlResponse = body.SAMLResponse;

    const idp = createIdp(trustedResponseCertificates(originalSamlResponse));
    const sp = createSp(origin);
    const { extract } = await sp.parseLoginResponse(idp, "post", { body });

    const attributes = extract.attributes ?? {};
    const nameID = extract.nameID ?? "";
    const rawSessionIndex = extract.sessionIndex?.sessionIndex;
    const sessionIndex = Array.isArray(rawSessionIndex)
      ? (rawSessionIndex[0] ?? "")
      : (rawSessionIndex ?? "");

    const user = ldapUserFromSaml(attributes, nameID);
    if (!user.username) {
      return loginRedirect(req.url, "saml");
    }

    const token = await createLdapSessionToken(user);
    const nextPath = safeNextPath(
      typeof body.RelayState === "string" ? body.RelayState : "/"
    );
    const response = NextResponse.redirect(new URL(nextPath, origin), 303);
    applyLdapSessionCookie(response, token, req);
    if (nameID) {
      applySamlLogoutCookies(response, nameID, sessionIndex, req);
    }
    return response;
  } catch (error) {
    const message = error instanceof Error ? error.message : "Unknown SAML error";
    console.error("SAML callback failed", {
      details: message,
      responseCertificates: describedCertificates(originalSamlResponse),
    });
    const code = /Missing (TENANT_ID|NEXT_PUBLIC_BASE_URL|JWT_SECRET)|JWT_SECRET must be at least/.test(
      message
    )
      ? "saml_config"
      : "saml";
    return loginRedirect(req.url, code);
  }
}
