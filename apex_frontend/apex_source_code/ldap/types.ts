export type LdapUser = {
  id: string;
  username: string;
  email: string;
  firstName: string;
  lastName: string;
  displayName: string;
  role: string;
  authProvider: "ldap";
  dn: string;
  department: string;
  title: string;
  telephone: string;
  employeeNumber: string;
  groups: string[];
};

export type LdapConfig = {
  server: string;
  port: number;
  domain: string;
  baseDn: string;
  useSsl: boolean;
  useTls: boolean;
  alternateServer: string | null;
  alternatePort: number | null;
  searchFilter: string | null;
  allowSelfSignedCerts: boolean;
};

export type LdapAuthFailureCode =
  | "bad_request"
  | "invalid_credentials"
  | "account_suspended"
  | "config_error"
  | "unreachable";

export class LdapAuthError extends Error {
  readonly code: LdapAuthFailureCode;
  readonly status: number;

  constructor(code: LdapAuthFailureCode, message: string, status: number) {
    super(message);
    this.name = "LdapAuthError";
    this.code = code;
    this.status = status;
  }
}
