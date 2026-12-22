import { LdapAuthError, type LdapConfig } from "@/ldap/types";

export {
  isLdapLoginEnabled,
  isSsoLoginEnabled,
  isWfaLoginEnabled,
  ldapLoginDisabledMessage,
  ldapLoginBypassStatus,
} from "@/lib/auth/auth-methods";

function readFlag(name: string): boolean {
  return (process.env[name] || "").trim().toLowerCase() === "true";
}

function readBoolean(name: string, defaultValue: boolean = false): boolean {
  const value = (process.env[name] || "").trim().toLowerCase();
  if (value === "true") return true;
  if (value === "false") return false;
  return defaultValue;
}

function readInt(name: string, fallback?: number): number | null {
  const raw = process.env[name]?.trim();
  if (!raw) return fallback ?? null;
  const n = Number.parseInt(raw, 10);
  if (Number.isNaN(n) || n <= 0 || n > 65535) {
    throw new LdapAuthError(
      "config_error",
      `LDAP config error: ${name} must be a valid port.`,
      500
    );
  }
  return n;
}

export function isLdapAuthEnabled(): boolean {
  return (process.env.AUTH_PROVIDER || "").trim().toLowerCase() === "ldap";
}

export function getLdapConfig(): LdapConfig {
  const server = process.env.LDAP_SERVER?.trim();
  const domain = process.env.LDAP_DOMAIN?.trim();
  const baseDn = process.env.LDAP_BASE_DN?.trim();
  const port = readInt("LDAP_PORT");

  const missing: string[] = [];
  if (!server) missing.push("LDAP_SERVER");
  if (!port) missing.push("LDAP_PORT");
  if (!domain) missing.push("LDAP_DOMAIN");
  if (!baseDn) missing.push("LDAP_BASE_DN");

  if (missing.length > 0) {
    throw new LdapAuthError(
      "config_error",
      `LDAP config error: Missing required env var: ${missing[0]}`,
      500
    );
  }

  const useSsl = readFlag("LDAP_USE_SSL");
  const useTls = readFlag("LDAP_USE_TLS");
  const searchFilter = process.env.LDAP_SEARCH_FILTER?.trim() || null;
  const alternateServer = process.env.LDAP_SERVER_ALTERNATE?.trim() || null;
  const alternatePort = readInt("LDAP_PORT_ALTERNATE") ?? (alternateServer ? port : null);
  const allowSelfSignedCerts = readBoolean("LDAP_ALLOW_SELF_SIGNED_CERTS", false);

  return {
    server: server!,
    port: port!,
    domain: domain!,
    baseDn: baseDn!,
    useSsl,
    useTls,
    alternateServer,
    alternatePort,
    searchFilter,
    allowSelfSignedCerts,
  };
}

export function ldapUrl(host: string, port: number, useSsl: boolean): string {
  return `${useSsl ? "ldaps" : "ldap"}://${host}:${port}`;
}

export function ldapServerUrls(config: LdapConfig): string[] {
  const urls = [ldapUrl(config.server, config.port, config.useSsl)];
  if (config.alternateServer && config.alternatePort) {
    const alt = ldapUrl(
      config.alternateServer,
      config.alternatePort,
      config.useSsl
    );
    if (alt !== urls[0]) urls.push(alt);
  }
  return urls;
}
