import tls from "node:tls";
import { Client } from "ldapts";
import { getLdapConfig, ldapServerUrls } from "@/ldap/config";
import { buildBindDns, buildSearchFilters } from "@/ldap/dn";
import {
  classifyLdapError,
  isAccountSuspendedError,
  isInvalidCredentialsError,
  isInvalidDnError,
  isUnreachableError,
} from "@/ldap/errors";
import { mapSearchEntryToUser, type LdapSearchRecord } from "@/ldap/map-user";
import { log } from "@/ldap/safe-log";
import { LdapAuthError, type LdapConfig, type LdapUser } from "@/ldap/types";

const SEARCH_ATTRIBUTES = [
  "uid",
  "cn",
  "mail",
  "givenName",
  "sn",
  "displayName",
  "sAMAccountName",
  "userPrincipalName",
  "memberOf",
  "title",
  "department",
  "telephoneNumber",
  "mobile",
  "employeeNumber",
  "employeeID",
  "ou",
];

function tlsErrorCode(error: unknown): string {
  if (!error || typeof error !== "object") return "";
  const rec = error as { code?: unknown };
  return typeof rec.code === "string" ? rec.code : "";
}

function tlsErrorMessage(error: unknown): string {
  if (error instanceof Error) return error.message;
  return String(error ?? "");
}

function isTlsCertError(error: unknown): boolean {
  const code = tlsErrorCode(error);
  const message = tlsErrorMessage(error).toLowerCase();
  return (
    code === "UNABLE_TO_VERIFY_LEAF_SIGNATURE" ||
    code === "DEPTH_ZERO_SELF_SIGNED_CERT" ||
    code === "SELF_SIGNED_CERT_IN_CHAIN" ||
    code === "CERT_HAS_EXPIRED" ||
    code === "ERR_TLS_CERT_ALTNAME_INVALID" ||
    message.includes("unable to verify the first certificate") ||
    message.includes("self signed") ||
    message.includes("certificate")
  );
}

/**
 * Compare two X.509 subject/issuer objects on the identity fields that
 * matter for trust-store matching. Diagnostic use only.
 */
function subjectMatches(
  a: Record<string, unknown> | undefined,
  b: Record<string, unknown> | undefined
): boolean {
  if (!a || !b) return false;
  const fields = ["CN", "O", "OU", "C", "ST", "L"] as const;
  return fields.every((f) => JSON.stringify(a[f]) === JSON.stringify(b[f]));
}

/**
 * Diagnostic: connect to the LDAP server with certificate verification
 * disabled and log the presented certificate. Distinguishes a self-signed
 * cert, an untrusted internal CA, an incomplete chain, or an expired cert.
 * Never logs credentials.
 */
function diagnoseLdapTls(url: string): void {
  try {
    const parsed = new URL(url);
    const host = parsed.hostname;
    const port = Number(parsed.port) || 636;
    let timeout: ReturnType<typeof setTimeout> | undefined;
    const socket = tls.connect(
      { host, port, servername: host, rejectUnauthorized: false },
      () => {
        if (timeout) clearTimeout(timeout);
        try {
          const cert = socket.getPeerCertificate();
          const subject = cert.subject ?? {};
          const issuer = cert.issuer ?? {};
          const extraCa = process.env.NODE_EXTRA_CA_CERTS || "";

          // Check whether the issuing CA is present in Node's default trust
          // store. The element shape of tls.rootCertificates varies across
          // @types/node versions (object with `subject` vs PEM string), so
          // cast defensively and guard with a runtime type check.
          let issuerInNodeTrustStore = false;
          try {
            for (const root of tls.rootCertificates) {
              const rootRec = root as unknown as {
                subject?: Record<string, unknown>;
              };
              if (
                rootRec &&
                typeof rootRec === "object" &&
                rootRec.subject &&
                subjectMatches(
                  rootRec.subject,
                  issuer as Record<string, unknown>
                )
              ) {
                issuerInNodeTrustStore = true;
                break;
              }
            }
          } catch {
            issuerInNodeTrustStore = false;
          }

          log.warn("LDAP TLS diagnostic: certificate details", {
            url,
            subjectCN: subject.CN,
            issuerCN: issuer.CN,
            subjectO: subject.O,
            issuerO: issuer.O,
            validFrom: cert.valid_from,
            validTo: cert.valid_to,
            selfSigned: JSON.stringify(subject) === JSON.stringify(issuer),
            fingerprint256: cert.fingerprint256,
            // Trust-store diagnostics
            issuerInNodeTrustStore,
            nodeExtraCaCertsSet: extraCa.length > 0,
            nodeExtraCaCertsLength: extraCa.length,
          });
        } finally {
          socket.end();
        }
      }
    );
    timeout = setTimeout(() => socket.destroy(), 5000);
    socket.on("error", (err) => {
      if (timeout) clearTimeout(timeout);
      log.warn("LDAP TLS diagnostic: connect error", url, err);
    });
  } catch (err) {
    log.warn("LDAP TLS diagnostic: failed", url, err);
  }
}

async function withClient<T>(
  url: string,
  config: LdapConfig,
  fn: (client: Client) => Promise<T>
): Promise<T> {
  const tlsOptions = {
    rejectUnauthorized: !config.allowSelfSignedCerts
  };

  const client = new Client({
    url,
    timeout: 10_000,
    connectTimeout: 8_000,
    strictDN: false,
    tlsOptions,
  });

  try {
    if (config.useTls && !config.useSsl) {
      await client.startTLS({ rejectUnauthorized: !config.allowSelfSignedCerts });
    }
    return await fn(client);
  } finally {
    try {
      await client.unbind();
    } catch {
      /* ignore */
    }
  }
}

async function bindFirstMatchingDn(
  client: Client,
  username: string,
  password: string,
  config: LdapConfig
): Promise<string> {
  const dns = buildBindDns(username, config);
  let lastError: unknown;

  log.info("LDAP bind: trying DN patterns", {
    count: dns.length,
    dns,
  });

  for (const dn of dns) {
    try {
      await client.bind(dn, password);
      log.info("LDAP bind: success", { dn });
      return dn;
    } catch (error) {
      lastError = error;
      log.warn("LDAP bind: attempt failed", {
        dn,
        name: error instanceof Error ? error.name : typeof error,
        code: (error as { code?: unknown })?.code,
        message: error instanceof Error ? error.message : String(error),
      });
      if (isAccountSuspendedError(error)) throw error;
      if (isUnreachableError(error)) throw error;
      if (isInvalidCredentialsError(error) || isInvalidDnError(error)) {
        continue;
      }
      throw error;
    }
  }

  log.warn("LDAP bind: all DN patterns failed", {
    lastErrorName: lastError instanceof Error ? lastError.name : typeof lastError,
    lastErrorCode: (lastError as { code?: unknown })?.code,
    lastErrorMessage:
      lastError instanceof Error ? lastError.message : String(lastError),
  });

  throw lastError ?? new LdapAuthError(
    "invalid_credentials",
    "Invalid username or password.",
    401
  );
}

async function searchBoundUser(
  client: Client,
  username: string,
  config: LdapConfig
): Promise<LdapSearchRecord | null> {
  const filters = buildSearchFilters(username, config);
  for (const filter of filters) {
    try {
      const { searchEntries } = await client.search(config.baseDn, {
        scope: "sub",
        filter,
        sizeLimit: 1,
        timeLimit: 8,
        attributes: SEARCH_ATTRIBUTES,
      });
      const entry = searchEntries[0];
      if (entry) return entry as LdapSearchRecord;
    } catch (error) {
      log.warn("LDAP user search failed for filter", filter, error);
    }
  }
  return null;
}

async function authenticateAtUrl(
  url: string,
  config: LdapConfig,
  username: string,
  password: string
): Promise<LdapUser> {
  return withClient(url, config, async (client) => {
    const boundDn = await bindFirstMatchingDn(client, username, password, config);
    const entry = await searchBoundUser(client, username, config);
    return mapSearchEntryToUser(username, boundDn, entry);
  });
}

/**
 * Direct-bind LDAP authentication. Tries documented DN patterns, then
 * reads directory attributes for later use. Never logs the password.
 */
export async function authenticateLdap(
  username: string,
  password: string
): Promise<LdapUser> {
  const config = getLdapConfig();
  const urls = ldapServerUrls(config);
  log.info("LDAP auth attempt", {
    servers: urls,
    useSsl: config.useSsl,
    useTls: config.useTls,
    allowSelfSignedCerts: config.allowSelfSignedCerts,
    baseDn: config.baseDn,
  });
  let lastError: unknown;

  for (const url of urls) {
    try {
      const user = await authenticateAtUrl(url, config, username, password);
      log.info("LDAP bind succeeded for user", user.username);
      return user;
    } catch (error) {
      lastError = error;
      if (isTlsCertError(error)) {
        log.warn("LDAP TLS certificate verification failed", {
          url,
          code: tlsErrorCode(error),
          message: tlsErrorMessage(error),
          allowSelfSignedCerts: config.allowSelfSignedCerts,
        });
        diagnoseLdapTls(url);
      }
      if (isAccountSuspendedError(error) || isInvalidCredentialsError(error)) {
        throw classifyLdapError(error);
      }
      log.warn("LDAP server attempt failed", url, error);
    }
  }

  throw classifyLdapError(lastError);
}