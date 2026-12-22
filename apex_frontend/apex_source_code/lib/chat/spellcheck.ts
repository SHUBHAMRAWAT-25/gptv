/**
 * Phone-style spelling help for the chat composer.
 * Suggestions come from the SymSpell endpoint. This module only finds the
 * word at the cursor, applies capitalization, and caches the last lookup
 * so Space can accept it without waiting on the network.
 */

import { getSessionId } from "@/lib/api/api-client-helpers";
import { getJWTToken } from "@/lib/api/api-client";

export type SpellingAdvice = {
  /** The token the user actually typed. */
  keep: string;
  /** Replacement spellings, most likely first. Already matched to the typed capitalization. */
  suggestions: string[];
  /** Applied when the user presses space or punctuation. Null when the choice is ambiguous. */
  acceptOnSpace: string | null;
};

type SpellPayload = {
  suggestions?: string[];
  accept?: string | null;
};

const cache = new Map<string, SpellingAdvice | null>();
const inflight = new Map<string, Promise<SpellingAdvice | null>>();

function isWordChar(ch: string): boolean {
  return (ch >= "a" && ch <= "z") || (ch >= "A" && ch <= "Z") || ch === "'";
}

export function wordAtCaret(
  text: string,
  caret: number
): { word: string; start: number; end: number } | null {
  if (caret < 0 || caret > text.length) return null;
  const leftIsWord = caret > 0 && isWordChar(text[caret - 1] ?? "");
  const rightIsWord = caret < text.length && isWordChar(text[caret] ?? "");
  if (!leftIsWord && !rightIsWord) return null;

  let start = caret;
  let end = caret;
  while (start > 0 && isWordChar(text[start - 1] ?? "")) start--;
  while (end < text.length && isWordChar(text[end] ?? "")) end++;
  while (start < end && text[start] === "'") start++;
  while (end > start && text[end - 1] === "'") end--;
  if (end - start < 3) return null;

  const word = text.slice(start, end);
  if (!/^[A-Za-z][A-Za-z']*[A-Za-z]$/.test(word) && !/^[A-Za-z]{3,}$/.test(word)) {
    return null;
  }

  const before = start > 0 ? text[start - 1] ?? "" : "";
  const after = end < text.length ? text[end] ?? "" : "";
  if ((before && "@/\\_:".includes(before)) || (after && "@/\\_:".includes(after))) return null;

  const letters = word.replace(/'/g, "");
  const allCaps = letters === letters.toUpperCase() && letters !== letters.toLowerCase();
  const hasInnerCap = /[A-Z]/.test(word.slice(1));
  if (hasInnerCap && !allCaps) return null;
  if (allCaps && letters.length <= 4) return null;

  return { word, start, end };
}

export function matchCase(source: string, replacement: string): string {
  const letters = source.replace(/'/g, "");
  if (letters.length > 0 && letters === letters.toUpperCase() && letters !== letters.toLowerCase()) {
    return replacement.toUpperCase();
  }
  const first = source[0] ?? "";
  if (first && first === first.toUpperCase() && first !== first.toLowerCase()) {
    return replacement.charAt(0).toUpperCase() + replacement.slice(1);
  }
  return replacement;
}

function shouldSkip(raw: string, learned: ReadonlySet<string>): boolean {
  const lower = raw.toLowerCase();
  if (lower.length < 3 || learned.has(lower)) return true;
  return /^[a-z]+(?:n't|'s|'re|'ve|'ll|'d|'m)$/.test(lower);
}

function withCase(raw: string, advice: SpellingAdvice): SpellingAdvice {
  const suggestions = advice.suggestions.map((word) => matchCase(raw, word));
  const accept = advice.acceptOnSpace ? matchCase(raw, advice.acceptOnSpace) : null;
  return { keep: raw, suggestions, acceptOnSpace: accept };
}

/** Last completed lookup for this word, or null when there is nothing to show yet. */
export function peekSpellingAdvice(raw: string, learned: ReadonlySet<string>): SpellingAdvice | null {
  if (shouldSkip(raw, learned)) return null;
  const hit = cache.get(raw.toLowerCase());
  if (!hit) return null;
  return withCase(raw, hit);
}

async function requestAdvice(lower: string): Promise<SpellingAdvice | null> {
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  const token = await getJWTToken();
  if (token) headers.Authorization = `Bearer ${token}`;
  try {
    const sessionId = getSessionId();
    if (sessionId) headers["x-session-id"] = sessionId;
  } catch {
    /* session id is optional for this lookup */
  }

  const response = await fetch("/api/spell", {
    method: "POST",
    headers,
    credentials: "include",
    body: JSON.stringify({ word: lower }),
  });
  if (!response.ok) throw new Error("spell lookup failed");
  const data = (await response.json()) as SpellPayload;
  const suggestions = (data.suggestions ?? [])
    .map((word) => word.toLowerCase())
    .filter((word) => word && word !== lower)
    .slice(0, 3);
  if (!suggestions.length) return null;
  const accept = data.accept ? data.accept.toLowerCase() : null;
  const ordered = accept
    ? [accept, ...suggestions.filter((word) => word !== accept)].slice(0, 3)
    : suggestions;
  return {
    keep: lower,
    suggestions: ordered,
    acceptOnSpace: accept,
  };
}

export function fetchSpellingAdvice(
  raw: string,
  learned: ReadonlySet<string>
): Promise<SpellingAdvice | null> {
  if (shouldSkip(raw, learned)) return Promise.resolve(null);
  const lower = raw.toLowerCase();
  if (cache.has(lower)) {
    const hit = cache.get(lower) ?? null;
    return Promise.resolve(hit ? withCase(raw, hit) : null);
  }
  let pending = inflight.get(lower);
  if (!pending) {
    pending = requestAdvice(lower)
      .then((advice) => {
        cache.set(lower, advice);
        return advice;
      })
      .catch(() => null)
      .finally(() => {
        inflight.delete(lower);
      });
    inflight.set(lower, pending);
  }
  return pending.then((advice) => (advice ? withCase(raw, advice) : null));
}

export async function autocorrectLastWord(text: string, learned: ReadonlySet<string>): Promise<string> {
  const match = /([A-Za-z][A-Za-z']*)$/.exec(text);
  if (!match || match[1].length < 3) return text;
  const advice = await fetchSpellingAdvice(match[1], learned);
  if (!advice?.acceptOnSpace || advice.acceptOnSpace === match[1]) return text;
  return text.slice(0, match.index) + advice.acceptOnSpace;
}
