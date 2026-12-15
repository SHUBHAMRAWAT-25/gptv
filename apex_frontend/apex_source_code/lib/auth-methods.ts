/**
 * Which sign-in methods are available.
 *
 * Each flag defaults to on. Set the env var to false/0/no/off to turn that
 * method off. Restart the app after changing these.
 *
 * - LDAP_LOGIN_ENABLED — username and password form, POST /api/auth/ldap/login
 * - SSO_LOGIN_ENABLED  — Microsoft SAML ("Sign in with Microsoft")
 * - WFA_LOGIN_ENABLED  — Akamai / proxy header X-Proxy-Remote-User
 */

function readEnabledFlag(name: string, defaultValue = true): boolean {
  const value = (process.env[name] || "").trim().toLowerCase();
  if (value === "false" || value === "0" || value === "no" || value === "off") {
    return false;
  }
  if (value === "true" || value === "1" || value === "yes" || value === "on") {
    return true;
  }
  return defaultValue;
}

export function isLdapLoginEnabled(): boolean {
  return readEnabledFlag("LDAP_LOGIN_ENABLED", true);
}

export function isSsoLoginEnabled(): boolean {
  return readEnabledFlag("SSO_LOGIN_ENABLED", true);
}

export function isWfaLoginEnabled(): boolean {
  return readEnabledFlag("WFA_LOGIN_ENABLED", true);
}

export function ldapLoginDisabledMessage(): string {
  return isSsoLoginEnabled()
    ? "Password sign-in is currently disabled. Use Microsoft sign-in."
    : "Password sign-in is currently disabled.";
}

/** Dev-only LDAP skip — driven by .env.local (LDAP_LOGIN_BYPASS, LDAP_LOGIN_BYPASS_USER). */
export function ldapLoginBypassStatus(): {
  enabled: boolean;
  defaultUser: string;
} {
  const raw = (process.env.LDAP_LOGIN_BYPASS || "").trim().toLowerCase();
  const flagOn =
    raw === "1" || raw === "true" || raw === "yes" || raw === "on";
  const appEnv = (
    process.env.APEX_APP_ENV ||
    process.env.NODE_ENV ||
    ""
  )
    .trim()
    .toLowerCase();
  const defaultUser =
    process.env.LDAP_LOGIN_BYPASS_USER?.trim() || "testuser";
  return {
    enabled: flagOn && appEnv !== "production",
    defaultUser,
  };
}
