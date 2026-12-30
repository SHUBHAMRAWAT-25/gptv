import { NextRequest, NextResponse } from "next/server";
import { enforceServerSideIdamFeatures } from "@/lib/config/app-security-config";
import {
  accessFromValidationEnvelope,
  isFeatureAllowedById,
  type FeatureAccessContext,
} from "@/lib/auth/idam-feature-access";
import { fetchIdamValidationJson, resolveIdamInputString } from "@/lib/server/idam-validation-server";

export async function getServerFeatureAccess(
  request: NextRequest,
  inputOverride: string | null = null
): Promise<FeatureAccessContext> {
  const input = resolveIdamInputString(request, inputOverride);
  let r: Awaited<ReturnType<typeof fetchIdamValidationJson>>;
  try {
    r = await fetchIdamValidationJson(input);
  } catch {
    // IDAM unreachable: only universal features are allowed
    return { skipped: true, accessMap: {} };
  }
  // OLD:
  // const r = await fetchIdamValidationJson(input);
  if (r.ok === false) {
    return { skipped: false, accessMap: {} };
  }
  if (r.skipped === true) {
    return { skipped: true, accessMap: {} };
  }
  return accessFromValidationEnvelope(
    (r as { ok: true; skipped: false; data: unknown }).data
  );
}

export function forbiddenFeatureResponse(featureId: string): NextResponse {
  return NextResponse.json(
    {
      success: false,
      message: `Forbidden: feature "${featureId}" is not enabled for this user.`,
    },
    { status: 403 }
  );
}

/**
 * Returns a 403 NextResponse if IDAM denies the feature; otherwise null.
 * Also denies when IDAM is not configured or unreachable.
 * No-op when enforcement is off (typical local dev).
 */
export async function assertFeatureAllowed(
  request: NextRequest,
  featureId: string,
  inputOverride: string | null = null
): Promise<NextResponse | null> {
  if (!enforceServerSideIdamFeatures()) {
    return null;
  }
  const ctx = await getServerFeatureAccess(request, inputOverride);
  if (isFeatureAllowedById(featureId, ctx)) {
    return null;
  }
  return forbiddenFeatureResponse(featureId);
}
