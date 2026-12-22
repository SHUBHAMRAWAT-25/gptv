"use client";

import { useCallback, useEffect, useState } from "react";

import { getJWTToken } from "@/lib/api/api-client";

/** Feature-list mode / backend hint for the Knowledge Base item. */
export const KNOWLEDGE_BASE_MODE = "knowledge base";

/**
 * Whether the Knowledge Base item should be shown. Driven by the backend flag
 * (KNOWLEDGE_BASE_ENABLED) through /api/knowledge-base/status, so it can be switched without a
 * frontend rebuild. Re-checked when the window regains focus. Hidden on any error.
 */
export function useKnowledgeBaseStatus(): boolean {
  const [enabled, setEnabled] = useState(false);

  const load = useCallback(async () => {
    try {
      // The route checks the Authorization header; the login cookie alone gets a 401.
      const token = await getJWTToken().catch(() => null);
      const res = await fetch("/api/knowledge-base/status", {
        headers: token ? { Authorization: `Bearer ${token}` } : {},
        cache: "no-store",
      });
      if (!res.ok) {
        setEnabled(false);
        return;
      }
      const data = (await res.json()) as { enabled?: boolean; configured?: boolean };
      setEnabled(data.enabled === true && data.configured === true);
    } catch {
      setEnabled(false);
    }
  }, []);

  useEffect(() => {
    void load();
    const onFocus = () => void load();
    window.addEventListener("focus", onFocus);
    return () => window.removeEventListener("focus", onFocus);
  }, [load]);

  return enabled;
}
