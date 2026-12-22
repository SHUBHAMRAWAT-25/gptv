/**
 * Client helper: POST /api/auth/ldap/bypass when LDAP_LOGIN_BYPASS=1 in .env.local.
 */

export async function ensureLdapDevBypassSession(
  username?: string
): Promise<boolean> {
  try {
    const res = await fetch("/api/auth/ldap/bypass", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      credentials: "include",
      body: JSON.stringify(
        username && username.trim() ? { username: username.trim() } : {}
      ),
    });
    return res.ok;
  } catch {
    return false;
  }
}