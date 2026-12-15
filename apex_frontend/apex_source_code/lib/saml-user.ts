import type { LdapUser } from "@/ldap/types";

function first(value: string | string[] | undefined): string {
  if (typeof value === "string") return value.trim();
  if (Array.isArray(value)) {
    const found = value.find((item) => item.trim());
    return found?.trim() ?? "";
  }
  return "";
}

function claim(
  attributes: Record<string, string | string[]>,
  ...keys: string[]
): string {
  const wanted = new Set(keys.map((key) => key.toLowerCase()));
  for (const [name, raw] of Object.entries(attributes)) {
    const leaf = (name.split("/").pop() ?? name).toLowerCase();
    if (!wanted.has(leaf) && !wanted.has(name.toLowerCase())) continue;
    const value = first(raw);
    if (value) return value;
  }
  return "";
}

export function ldapUserFromSaml(
  attributes: Record<string, string | string[]> | undefined,
  nameID: string
): LdapUser {
  const attrs = attributes ?? {};
  const email =
    claim(attrs, "emailaddress", "email", "mail", "upn") ||
    (nameID.includes("@") ? nameID : "");
  const username =
    claim(attrs, "samaccountname", "uid", "unique_name") ||
    (email.includes("@") ? email.split("@")[0] : email) ||
    (nameID.includes("@") ? nameID.split("@")[0] : nameID);

  const firstName = claim(attrs, "givenname", "firstname");
  const lastName = claim(attrs, "surname", "lastname", "sn");
  const displayName =
    claim(attrs, "displayname") ||
    [firstName, lastName].filter(Boolean).join(" ") ||
    claim(attrs, "name") ||
    username;

  return {
    id: claim(attrs, "objectidentifier", "uid") || email || username,
    username,
    email,
    firstName,
    lastName,
    displayName,
    role: "member",
    authProvider: "ldap",
    dn: "",
    department: claim(attrs, "department"),
    title: claim(attrs, "title", "jobtitle"),
    telephone: "",
    employeeNumber: claim(attrs, "employeeid", "employeenumber"),
    groups: [],
  };
}
