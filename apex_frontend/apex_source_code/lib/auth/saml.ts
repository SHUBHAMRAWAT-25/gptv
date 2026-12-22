import * as saml from "samlify";

// Azure AD responses are verified by signature. Schema files are not shipped
// with this app, matching SAML-SSO-with-Azure-AD.
saml.setSchemaValidator({
  validate: () => Promise.resolve("skipped"),
});

// Microsoft signed the reference app's login response with this certificate,
// which is not the certificate downloaded from the enterprise application.
const DEFAULT_RESPONSE_SIGNING_FINGERPRINT =
  "2D:7E:14:A6:40:3C:AA:27:AC:74:2D:E5:89:A0:DF:34:2E:D6:35:7C:BD:F6:67:96:57:A8:30:3F:3F:53:E4:84";

export function samlBaseUrl(fallbackOrigin?: string): string {
  const configured = process.env.NEXT_PUBLIC_BASE_URL?.trim();
  const raw = configured || fallbackOrigin?.trim();
  if (!raw) {
    throw new Error("Missing NEXT_PUBLIC_BASE_URL");
  }
  return raw.endsWith("/") ? raw : `${raw}/`;
}

function signingCertificates(extra: string[] = []): string[] {
  const fromEnv = (process.env.IDP_SIGNING_CERT ?? "")
    .replace(/\\n/g, "\n")
    .trim();
  return [fromEnv, ...extra].filter((cert) => cert.length > 0);
}

export function responseSigningFingerprint(): string {
  return (
    process.env.SAML_RESPONSE_CERT_FINGERPRINT?.trim() ||
    DEFAULT_RESPONSE_SIGNING_FINGERPRINT
  );
}

export function createIdp(extraSigningCerts: string[] = []) {
  const tenantId = process.env.TENANT_ID?.trim();
  if (!tenantId) {
    throw new Error("Missing TENANT_ID");
  }

  const certs = signingCertificates(extraSigningCerts);
  return saml.IdentityProvider({
    entityID: `https://sts.windows.net/${tenantId}/`,
    wantAuthnRequestsSigned: false,
    singleSignOnService: [
      {
        Binding: "urn:oasis:names:tc:SAML:2.0:bindings:HTTP-Redirect",
        Location: `https://login.microsoftonline.com/${tenantId}/saml2`,
      },
    ],
    singleLogoutService: [
      {
        Binding: "urn:oasis:names:tc:SAML:2.0:bindings:HTTP-Redirect",
        Location: `https://login.microsoftonline.com/${tenantId}/saml2`,
      },
    ],
    ...(certs.length > 0
      ? { signingCert: certs.length === 1 ? certs[0] : certs }
      : {}),
  });
}

export function createSp(fallbackOrigin?: string) {
  const base = samlBaseUrl(fallbackOrigin);
  return saml.ServiceProvider({
    entityID: `${base}api/auth/saml/metadata`,
    authnRequestsSigned: false,
    assertionConsumerService: [
      {
        Binding: "urn:oasis:names:tc:SAML:2.0:bindings:HTTP-POST",
        Location: `${base}api/auth/saml/callback`,
      },
    ],
    singleLogoutService: [
      {
        Binding: "urn:oasis:names:tc:SAML:2.0:bindings:HTTP-Redirect",
        Location: `${base}api/auth/saml/logout/callback`,
      },
    ],
  });
}
