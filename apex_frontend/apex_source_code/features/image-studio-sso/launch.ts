// Image Studio sign-in (backend flag IMAGE_GEN_SSO_ENABLED, default off).
// When /api/image-generation/status says "sso": true, the Image generation bubble asks the
// backend for a one-time link that signs the user in to the Image Studio, instead of opening
// the plain IMAGE_GEN_REDIRECT_URL (which shows the Studio's login page).

/** True when the status reply says the bubble should use a sign-in link. */
export function isImageStudioSsoOn(status: unknown): boolean {
  return typeof status === "object" && status !== null && (status as { sso?: unknown }).sso === true;
}

/** A fresh one-time sign-in link, or null if the backend gives none (caller falls back). */
export async function fetchImageStudioLaunchUrl(token: string | null): Promise<string | null> {
  try {
    const res = await fetch("/api/image-generation/launch", {
      method: "POST",
      headers: token ? { Authorization: `Bearer ${token}` } : {},
      cache: "no-store",
    });
    if (!res.ok) return null;
    const data = (await res.json()) as { url?: unknown };
    const url = typeof data.url === "string" ? data.url : "";
    return /^https?:\/\//i.test(url) ? url : null;
  } catch {
    return null;
  }
}
