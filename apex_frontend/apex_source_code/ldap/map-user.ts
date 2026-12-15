import type { LdapUser } from "@/ldap/types";

type LdapAttributeValue = string | string[] | Buffer | Buffer[] | undefined;

export type LdapSearchRecord = {
  dn?: string;
  [key: string]: LdapAttributeValue;
};

function decodeAttr(value: unknown): string {
  if (value == null) return "";
  if (typeof value === "string") return value.trim();
  if (value instanceof Uint8Array) {
    return new TextDecoder("utf-8").decode(value).trim();
  }
  return String(value).trim();
}

function asString(value: LdapAttributeValue): string {
  if (value == null) return "";
  if (Array.isArray(value)) {
    return asString(value[0] as LdapAttributeValue);
  }
  return decodeAttr(value);
}

function asStringList(value: LdapAttributeValue, limit = 32): string[] {
  if (value == null) return [];
  const list = Array.isArray(value) ? value : [value];
  const out: string[] = [];
  for (const item of list) {
    const text = asString(item as LdapAttributeValue);
    if (text) out.push(text);
    if (out.length >= limit) break;
  }
  return out;
}

function pick(record: LdapSearchRecord, names: string[]): string {
  for (const name of names) {
    const value = asString(record[name]);
    if (value) return value;
  }
  return "";
}

export function mapSearchEntryToUser(
  username: string,
  boundDn: string,
  entry?: LdapSearchRecord | null
): LdapUser {
  const record = entry ?? {};
  const firstName = pick(record, ["givenName", "givenname", "gn"]);
  const lastName = pick(record, ["sn", "surname"]);
  const cn = pick(record, ["cn", "commonName"]);
  const displayName =
    pick(record, ["displayName", "displayname"]) ||
    [firstName, lastName].filter(Boolean).join(" ") ||
    cn ||
    username;
  const id =
    pick(record, ["uid", "sAMAccountName", "samaccountname", "objectGUID"]) ||
    username;
  const email = pick(record, ["mail", "userPrincipalName", "email"]);

  return {
    id,
    username,
    email,
    firstName,
    lastName,
    displayName,
    role: "member",
    authProvider: "ldap",
    dn: asString(record.dn) || boundDn,
    department: pick(record, ["department", "ou"]),
    title: pick(record, ["title"]),
    telephone: pick(record, ["telephoneNumber", "mobile", "homePhone"]),
    employeeNumber: pick(record, ["employeeNumber", "employeeID"]),
    groups: asStringList(record.memberOf),
  };
}

export function publicLdapUser(user: LdapUser): LdapUser {
  return {
    id: user.id,
    username: user.username,
    email: user.email,
    firstName: user.firstName,
    lastName: user.lastName,
    displayName: user.displayName,
    role: user.role,
    authProvider: "ldap",
    dn: user.dn,
    department: user.department,
    title: user.title,
    telephone: user.telephone,
    employeeNumber: user.employeeNumber,
    groups: [...user.groups],
  };
}