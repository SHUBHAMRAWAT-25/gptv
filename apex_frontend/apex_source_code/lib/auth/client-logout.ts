import { clearLoginIdCache } from "@/lib/api/api-client-helpers";
import { clearSymbolDepartment } from "@/lib/auth/userCookies";

type AppRouter = { push: (href: string) => void };

export async function logoutAndRedirect(
  router: AppRouter,
  fallback = "/login"
): Promise<void> {
  let redirected = false;
  try {
    clearLoginIdCache();
    clearSymbolDepartment();

    const response = await fetch("/api/auth/ldap/logout", {
      method: "POST",
      credentials: "include",
    });

    if (response.redirected) {
      redirected = true;
      window.location.href = response.url;
      return;
    }

    const data = (await response.json().catch(() => null)) as
      | { redirectTo?: string }
      | null;
    if (typeof data?.redirectTo === "string" && data.redirectTo.startsWith("/")) {
      redirected = true;
      if (data.redirectTo.startsWith("/api/auth/saml")) {
        window.location.assign(data.redirectTo);
      } else {
        router.push(data.redirectTo);
      }
    }
  } catch (error) {
    console.error("Error during logout:", error);
  } finally {
    if (!redirected) router.push(fallback);
  }
}
