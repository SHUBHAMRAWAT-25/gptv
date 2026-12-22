/**
 * Minimal audit events: user + feature (no message bodies).
 * Proxied to the Python backend via `/api/audit` (same rotating log as backend).
 */
import { getLoginIdSync } from "@/lib/api/api-client-helpers";
import { API_PATHS } from "@/lib/config/constants";
import { getJWTToken } from "@/lib/api/api-client";

export type AuditFeature =
  | "page_image_summary"
  | "page_chat"
  | string;

/**
 * Fire-and-forget; safe to call from client components.
 */
export async function logClientAudit(feature: AuditFeature): Promise<void> {
  if (typeof window === "undefined") return;
  try {
    const loginId = getLoginIdSync() || "anonymous";
    const jwtToken = await getJWTToken();
    const headers: HeadersInit = {
      "Content-Type": "application/json",
    };
    if (jwtToken) {
      headers["Authorization"] = `Bearer ${jwtToken}`;
    }
    await fetch("/api/audit", {
      method: "POST",
      headers,
      body: JSON.stringify({
        loginId,
        feature: String(feature).slice(0, 64),
        surface: "frontend",
      }),
    });
  } catch {
    /* ignore */
  }
}
