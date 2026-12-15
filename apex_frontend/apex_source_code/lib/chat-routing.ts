/**
 * Downgrade heavy server paths (mode "research") to normal chat for messages that
 * match the backend "direct" tier — greetings, short chit-chat, etc.
 * When the user explicitly checks Detailed / Research (`detailed === true`), we never
 * downgrade: the backend always runs the research pipeline for that turn.
 */

const GREETINGS = new Set([
  "hi",
  "hello",
  "hey",
  "thanks",
  "thank you",
  "bye",
  "goodbye",
  "good morning",
  "good afternoon",
  "good evening",
  "how are you",
  "what's up",
  "sup",
  "yo",
  "namaste",
  "ok",
  "okay",
  "sure",
  "got it",
  "understood",
  "nice",
  "great",
  "cool",
  "awesome",
]);

const META_PATTERNS = [
  "who are you",
  "what are you",
  "what can you do",
  "how do you work",
  "your name",
  "tell me about yourself",
  "what is your",
  "are you ai",
  "are you gpt",
  "help me",
];

const ACTION_WORDS = ["search", "find", "show", "list", "extract", "analyze", "analyse"];

const FOLLOWUP_EXACT = new Set([
  "yes",
  "no",
  "correct",
  "right",
  "exactly",
  "go ahead",
  "continue",
  "more",
]);

const FOLLOWUP_PREFIXES = ["elaborate", "explain more", "tell me more"];

/** Only strip heavy flags for real chitchat — *not* general knowledge / tasks (those should keep Detailed answer). */
function isChitchatOnlyStripHeavy(q: string): boolean {
  const qStrip = q.replace(/[!?.，。]+$/g, "").trim();
  if (GREETINGS.has(qStrip)) return true;

  if (/^h+i+$/i.test(qStrip) || /^h+e+y+$/i.test(qStrip)) return true;

  for (const g of GREETINGS) {
    if (g.length > 3 && q.startsWith(g)) return true;
  }

  if (META_PATTERNS.some((p) => q.includes(p))) return true;

  if (
    q.length < 15 &&
    !q.includes("?") &&
    !ACTION_WORDS.some((w) => q.includes(w))
  ) {
    return true;
  }

  if (FOLLOWUP_EXACT.has(q)) return true;
  for (const f of FOLLOWUP_PREFIXES) {
    if (q.startsWith(f)) return true;
  }

  return false;
}

export function normalizeHeavyModesForMessage(
  messageText: string,
  mode: string,
  detailed: boolean,
  options?: { hasAttachments?: boolean }
): { mode: string; detailed: boolean } {
  const m = (mode || "chat").toLowerCase();
  const d = !!detailed;

  // Presentation / PPT pipeline — always use backend ppt_orchestrator (no chitchat downgrade).
  if (m === "ppt") {
    return { mode: "ppt", detailed: false };
  }

  // Explicit "Research" checkbox — always use backend research (no chitchat downgrade).
  if (d) {
    return { mode: "research", detailed: true };
  }

  const heavy = m === "research";
  if (!heavy) {
    return { mode: mode || "chat", detailed: false };
  }

  const raw = (messageText || "").trim();
  if (!raw) {
    return { mode: "research", detailed: false };
  }

  if (isChitchatOnlyStripHeavy(raw.toLowerCase())) {
    return { mode: "chat", detailed: false };
  }

  return { mode: "research", detailed: false };
}
