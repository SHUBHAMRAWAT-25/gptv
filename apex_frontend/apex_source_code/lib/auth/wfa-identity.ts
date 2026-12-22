/**
 * WFA dev cookie identity — no dependency on app-security-config (avoids import cycles).
 */

export const WFA_DEV_COOKIE_NAME = "apex_wfa_remote_user";

const USER_RE = /^[\w.@+-]{1,256}$/;

export function sanitizeWfaDevUsername(
  raw: string | null | undefined
): string | null {
  const s = (raw ?? "").trim();
  if (!s || !USER_RE.test(s)) {
    return null;
  }
  return s;
}
