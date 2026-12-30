// Run: node --test lib/__tests__/idam-feature-access.test.ts
import { test, afterEach } from "node:test";
import assert from "node:assert/strict";
import { getFeatureAccess, isFeatureAllowedById } from "../auth/idam-feature-access.ts";

const realFetch = globalThis.fetch;
afterEach(() => {
  globalThis.fetch = realFetch;
});

const ALL = ["NSEGPT", "Image Summary", "Helpdesk Chatbot", "Marketplace"];
const UNIVERSAL = ["NSEGPT", "Image Summary"];

async function visible(body: unknown, status = 200): Promise<string[]> {
  globalThis.fetch = async () => new Response(JSON.stringify(body), { status });
  const ctx = await getFeatureAccess();
  return ALL.filter((id) => isFeatureAllowedById(id, ctx));
}
const row = (r: Record<string, unknown>) => ({ success: true, data: { result: [r] } });

test("IDAM not configured or unreachable: universal features only", async () => {
  assert.deepEqual(await visible({ success: true, data: { skipped: true } }), UNIVERSAL);
});

test("IDAM HTTP error: universal features only", async () => {
  assert.deepEqual(await visible({ success: false, data: null }, 500), UNIVERSAL);
});

test("network failure: universal features only", async () => {
  globalThis.fetch = async () => {
    throw new Error("down");
  };
  const ctx = await getFeatureAccess();
  assert.deepEqual(ALL.filter((id) => isFeatureAllowedById(id, ctx)), UNIVERSAL);
});

test("AUM_FEATURE_OPTIONS decides, by id or by name", async () => {
  assert.deepEqual(await visible(row({ AUM_FEATURE_OPTIONS: "1,2,3,4" })), ALL);
  assert.deepEqual(await visible(row({ AUM_FEATURE_OPTIONS: "3" })), [...UNIVERSAL, "Helpdesk Chatbot"]);
  assert.deepEqual(await visible(row({ AUM_FEATURE_OPTIONS: "Marketplace" })), [...UNIVERSAL, "Marketplace"]);
});

test("access level 1 does not bypass AUM_FEATURE_OPTIONS", async () => {
  assert.deepEqual(await visible(row({ ACCESS_LEVEL: 1, AUM_FEATURE_OPTIONS: null })), UNIVERSAL);
});
