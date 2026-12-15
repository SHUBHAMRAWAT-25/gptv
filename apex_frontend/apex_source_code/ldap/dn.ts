import type { LdapConfig } from "@/ldap/types";

const FILTER_ESCAPE: Record<string, string> = {
  "\\": "\\5c",
  "*": "\\2a",
  "(": "\\28",
  ")": "\\29",
  "\0": "\\00",
};

export function escapeLdapFilter(value: string): string {
  return value.replace(/[\\*()\0]/g, (ch) => FILTER_ESCAPE[ch] ?? ch);
}

export function sanitizeUsername(raw: string): string {
  return raw.trim();
}

export function isValidUsername(username: string): boolean {
  if (!username || username.length > 256) return false;
  return /^[A-Za-z0-9._@\\-]+$/.test(username);
}

export function buildBindDns(username: string, config: LdapConfig): string[] {
  const uid = username;
  const base = config.baseDn;
  const patterns = [
    `${uid}@${config.domain}`,
    `uid=${uid},${base}`,
    `uid=${uid},ou=People,${base}`,
    `uid=${uid},ou=Users,${base}`,
    `cn=${uid},${base}`,
    `cn=${uid},ou=People,${base}`,
    `cn=${uid},ou=Users,${base}`,
    `cn=${uid},cn=Users,${base}`,
  ];
  return [...new Set(patterns)];
}

export function buildSearchFilters(username: string, config: LdapConfig): string[] {
  const escaped = escapeLdapFilter(username);
  const custom = config.searchFilter
    ? config.searchFilter.split("{{username}}").join(escaped)
    : undefined;
  const filters = [
    custom,
    `(uid=${escaped})`,
    `(sAMAccountName=${escaped})`,
    `(userPrincipalName=${escaped}@${escapeLdapFilter(config.domain)})`,
    `(cn=${escaped})`,
    `(mail=${escaped})`,
  ].filter((value): value is string => Boolean(value?.trim()));
  return [...new Set(filters)];
}
