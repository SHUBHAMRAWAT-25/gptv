import type { NextRequest } from "next/server";
import { getProxyUserForRequest } from "@/lib/app-security-config";

/** Ensure each row exposes AUM_FEATURE_OPTIONS (Oracle key casing varies). */
export function normalizeIdamPayload(data: unknown): unknown {
  const d = data as { result?: unknown[] };
  if (!d || !Array.isArray(d.result)) return data;
  return {
    ...d,
    result: d.result.map((row) => {
      if (!row || typeof row !== "object") return row;
      const rec = row as Record<string, unknown>;
      if (typeof rec.AUM_FEATURE_OPTIONS === "string") return rec;
      const key = Object.keys(rec).find((k) => k.toUpperCase() === "AUM_FEATURE_OPTIONS");
      if (key != null && typeof rec[key] === "string") {
        return { ...rec, AUM_FEATURE_OPTIONS: rec[key] as string };
      }
      return rec;
    }),
  };
}

export function resolveIdamInputString(
  request: NextRequest,
  inputStringOverride: string | null
): string {
  const loginId = getProxyUserForRequest(request);
  const devFallback = (process.env.NEXT_PUBLIC_IDAM_DEV_LOGIN || "").trim();

  // If we have a loginId from headers (WFA or LDAP), use it
  // Otherwise fall back to dev fallback
  if (loginId) {
    return loginId.trim();
  }

  return (inputStringOverride != null && inputStringOverride.trim() !== "")
    ? inputStringOverride
    : devFallback || "";
}

export type IdamFetchResult =
  | { ok: true; skipped: true }
  | { ok: true; skipped: false; data: unknown }
  | { ok: false; status: number; body: string };

export async function fetchIdamValidationJson(
  inputString: string
): Promise<IdamFetchResult> {
  const idamBase = (process.env.NEXT_PUBLIC_API_BASE_URL_IDAM || "").trim();
  if (!idamBase) {
    return { ok: true, skipped: true };
  }

  const idamUrl = `${idamBase.replace(/\/$/, "")}/validation/`;
  const response = await fetch(idamUrl, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ input_string: inputString }),
  });

  if (!response.ok) {
    const errText = await response.text().catch(() => "");
    return { ok: false, status: response.status, body: errText };
  }

  const res = await response.json();
  return { ok: true, skipped: false, data: normalizeIdamPayload(res) };
}
