/**
 * Re-exports WFA dev identity helpers and dev impersonation policy from app-security-config.
 * @see lib/app-security-config.ts — APEX_APP_ENV, WFA_DEV_IMPERSONATION, production rules.
 */

export {
  WFA_DEV_COOKIE_NAME,
  sanitizeWfaDevUsername,
} from "@/lib/auth/wfa-identity";

export { isWfaDevImpersonationEnabled } from "@/lib/config/app-security-config";
