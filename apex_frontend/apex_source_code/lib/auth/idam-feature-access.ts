/**
 * IDAM /validation/ → AUM_FEATURE_OPTIONS is a comma-separated list of feature ids
 * that match {@link featuresData} `id` values in Header (e.g. "Helpdesk Chatbot", "Marketplace", "drhp").
 * NSEGPT (main chat) and Image Summary are always allowed in the UI (not stored in IDAM).
 * Access Control Logic:
 * - NSEGPT and Image Summary are allowed for every user
 * - Every other feature needs IDAM to respond and AUM_FEATURE_OPTIONS to list it, whatever the
 *   access level. IDAM not configured, down or failing means not allowed.
 */

export const UNIVERSAL_FEATURE_IDS = new Set<string>(["NSEGPT", "Image Summary"]);

export type FeatureAccessContext = {
  skipped: boolean;
  accessMap: Record<string, boolean>;
  accessLevel?: number; // 1, 2, 3, 4, etc.
};


function featureOptionsFromRow(row: Record<string, unknown> | undefined): string | undefined {
  if (!row) return undefined;
  const direct = row.AUM_FEATURE_OPTIONS;
  if (typeof direct === "string") return direct;
  const key = Object.keys(row).find((k) => k.toUpperCase() === "AUM_FEATURE_OPTIONS");
  if (key != null && typeof row[key] === "string") return row[key] as string;
  return undefined;
}

export function accessFromValidationEnvelope(data: unknown): FeatureAccessContext {
  const d = data as { skipped?: boolean; result?: Array<Record<string, unknown>> };
  if (d?.skipped) {
    return { skipped: true, accessMap: {} };
  }
  const raw = featureOptionsFromRow(d?.result?.[0]);
  const accessMap: Record<string, boolean> = {};
  let accessLevel: number | undefined;

  // Extract access level from the first row
  if (d?.result?.[0]) {
    const row = d.result[0] as Record<string, unknown>;
    // Check for access level in various possible field names
    const levelKey = Object.keys(row).find((k) =>
      k.toUpperCase().includes('ACCESS') ||
      k.toUpperCase().includes('LEVEL') ||
      k.toUpperCase().includes('ROLE') ||
      k.toUpperCase().includes('USER_ROLE')
    );
    if (levelKey && typeof row[levelKey] === 'number') {
      accessLevel = row[levelKey] as number;
    } else if (levelKey && typeof row[levelKey] === 'string') {
      const levelStr = (row[levelKey] as string).trim();
      if (levelStr) {
        const levelNum = parseInt(levelStr, 10);
        if (!isNaN(levelNum)) {
          accessLevel = levelNum;
        }
      }
    }
  }

  if (typeof raw === "string" && raw.trim()) {
    for (const part of raw.split(",")) {
      const k = part.trim();
      if (k) accessMap[k] = true;
    }
  }

  return { skipped: false, accessMap, accessLevel };
}

export function isFeatureAllowedById(
  featureId: string,
  ctx: FeatureAccessContext
): boolean {
  // Universal features are always accessible
  if (UNIVERSAL_FEATURE_IDS.has(featureId)) return true;

  // No answer from IDAM (not configured or unreachable): only universal features
  if (ctx.skipped) return false;
  // OLD:
  // // If IDAM is skipped (not configured), allow all features
  // if (ctx.skipped) return true;

  // Check if feature is explicitly allowed in accessMap
  // This checks the user's AUM_FEATURE_OPTIONS from the database
  if (ctx.accessMap[featureId]) return true;

  // Case-insensitive fallback check
  const lower = featureId.toLowerCase();
  for (const k of Object.keys(ctx.accessMap)) {
    if (ctx.accessMap[k] && k.toLowerCase() === lower) return true;
  }

  // Handle numeric ID lookup - check if featureId matches a numeric ID in accessMap
  // This handles cases where the database returns numeric IDs (1, 2, 3, 4)
  // but the frontend checks against feature names
  const featureIdNum = parseInt(featureId, 10);
  if (!isNaN(featureIdNum) && ctx.accessMap[featureIdNum.toString()]) {
    return true;
  }

  // Handle reverse lookup: if accessMap contains numeric IDs, check if any of them
  // corresponds to the featureId through a mapping
  // This is needed because the backend returns numeric IDs from the database
  // but the frontend uses feature names like "Helpdesk Chatbot" and "Marketplace"
  for (const [dbId, allowed] of Object.entries(ctx.accessMap)) {
    if (!allowed) continue;
    // Check if the numeric ID in accessMap corresponds to the featureId
    // by checking against known feature ID mappings
    const dbIdNum = parseInt(dbId, 10);
    if (isNaN(dbIdNum)) continue;
    
    // Map numeric IDs to feature names based on the database content
    // This is a best-effort mapping based on the expected database values
    const idToName: Record<number, string> = {
      1: "NSEGPT",
      2: "Image Summary",
      3: "Helpdesk Chatbot",
      4: "Marketplace"
    };
    
    const mappedName = idToName[dbIdNum];
    if (mappedName && mappedName.toLowerCase() === lower) {
      return true;
    }
  }

  return false;
}

/** GET /api/user/validation (no cross-request cache — avoids wrong user after WFA / dev header switch). */
export async function getFeatureAccess(): Promise<FeatureAccessContext> {
  try {
    const response = await fetch(`/api/user/validation`, {
      method: "GET",
      headers: { "Content-Type": "application/json" },
      credentials: "include",
      cache: "no-store",
    });
    const json = (await response.json()) as {
      success?: boolean;
      data?: unknown;
    };
    if (!json.success || json.data == null) {
      return { skipped: false, accessMap: {} };
    }
    return accessFromValidationEnvelope(json.data);
  } catch {
    return { skipped: false, accessMap: {} };
  }
}
