import { LdapAuthError } from "@/ldap/types";

const UNREACHABLE_CODES = new Set([
  "ENOTFOUND",
  "ECONNREFUSED",
  "ECONNRESET",
  "ETIMEDOUT",
  "ESOCKETTIMEDOUT",
  "EHOSTUNREACH",
  "ENETUNREACH",
]);

function errorCode(error: unknown): string {
  if (!error || typeof error !== "object") return "";
  const rec = error as { code?: unknown; errno?: unknown };
  if (typeof rec.code === "string") return rec.code;
  if (typeof rec.code === "number") return String(rec.code);
  if (typeof rec.errno === "string") return rec.errno;
  return "";
}

function errorMessage(error: unknown): string {
  if (error instanceof Error) return error.message;
  return String(error ?? "");
}

export function isInvalidCredentialsError(error: unknown): boolean {
  const code = errorCode(error);
  const message = errorMessage(error).toLowerCase();
  const name =
    error instanceof Error ? error.name : "";
  return (
    code === "49" ||
    code === "InvalidCredentialsError" ||
    name === "InvalidCredentialsError" ||
    message.includes("invalid credentials") ||
    message.includes("invalidcredentialserror")
  );
}

export function isInvalidDnError(error: unknown): boolean {
  const code = errorCode(error);
  const message = errorMessage(error).toLowerCase();
  const name = error instanceof Error ? error.name : "";
  return (
    code === "34" ||
    name === "InvalidDNSyntaxError" ||
    message.includes("invalid dn syntax")
  );
}

export function isUnreachableError(error: unknown): boolean {
  const code = errorCode(error);
  const message = errorMessage(error).toLowerCase();
  const name = error instanceof Error ? error.name : "";
  return (
    UNREACHABLE_CODES.has(code) ||
    name === "UnavailableError" ||
    name === "BusyError" ||
    message.includes("can't contact ldap") ||
    message.includes("connect etimedout") ||
    message.includes("connect econnrefused") ||
    message.includes("econnreset") ||
    message.includes("enotfound")
  );
}

export function isAccountSuspendedError(error: unknown): boolean {
  const message = errorMessage(error).toLowerCase();
  return (
    message.includes("data 533") ||
    message.includes("data 701") ||
    message.includes("data 775") ||
    message.includes("account is locked") ||
    message.includes("account disabled") ||
    message.includes("account suspended")
  );
}

export function classifyLdapError(error: unknown): LdapAuthError {
  if (error instanceof LdapAuthError) return error;
  if (isAccountSuspendedError(error)) {
    return new LdapAuthError(
      "account_suspended",
      "This account is locked or disabled.",
      403
    );
  }
  if (isUnreachableError(error)) {
    return new LdapAuthError(
      "unreachable",
      "LDAP server unreachable.",
      503
    );
  }
  if (isInvalidCredentialsError(error) || isInvalidDnError(error)) {
    return new LdapAuthError(
      "invalid_credentials",
      "Invalid username or password.",
      401
    );
  }
  return new LdapAuthError(
    "config_error",
    "LDAP authentication failed.",
    500
  );
}

export function userFacingLdapMessage(error: LdapAuthError): string {
  switch (error.code) {
    case "bad_request":
      return "Username and password are required.";
    case "invalid_credentials":
      return "Invalid username or password.";
    case "account_suspended":
      return "Your account is locked or disabled. Contact IT support.";
    case "unreachable":
      return "Company directory is unreachable. Please try again later.";
    case "config_error":
    default:
      return "Sign-in is temporarily unavailable. Please try again later.";
  }
}
