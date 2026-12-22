/**
 * Client-side persistence for chat message feedback (thumbs up / thumbs down).
 *
 * Why this exists
 * ---------------
 * The backend already persists feedback to the Oracle ``feedback`` table keyed
 * by ``(username, message_id)`` (see ``routes_feedback.py``). However the
 * client-generated ``message_id`` is NOT stable across page reloads:
 *
 *   - Live messages use a ``Date.now()`` id (see WelcomeScreen.tsx).
 *   - Reloaded history gets a ``loaded-<index>`` id because the backend only
 *     stores ``{ text, role }`` per message (see chat-storage.ts /
 *     routes_conversations.py).
 *
 * So the highlight that is driven purely by in-memory React state
 * (``feedbackGiven`` in ChatMessage.tsx) is lost the moment the page refreshes
 * or the chat is reopened, and a backend lookup by ``message_id`` could not
 * re-associate the stored row with the reloaded message.
 *
 * To keep the submitted highlight visible after refresh / reopen, we mirror the
 * user's choice in ``localStorage`` keyed by a STABLE fingerprint of the message
 * (chat id + role + content). The content does not change between the live view
 * and the reloaded view, so the fingerprint is stable and the highlight can be
 * restored reliably.
 *
 * This is intentionally a UI-layer concern: the authoritative analytics record
 * still lives in Oracle; localStorage only drives the visual state.
 */

const STORAGE_PREFIX = "apex:feedback:";

export type FeedbackValue = "positive" | "negative";

/**
 * Simple, fast, non-cryptographic hash (djb2). Good enough to build a unique
 * storage key for the (small) number of messages a single user has. Not used
 * for any security purpose.
 */
function djb2(str: string): string {
  let hash = 5381;
  for (let i = 0; i < str.length; i++) {
    hash = ((hash << 5) + hash + str.charCodeAt(i)) | 0;
  }
  return (hash >>> 0).toString(36);
}

/**
 * Compute a stable feedback key for a message.
 *
 * Includes ``chatId`` + ``role`` + ``content`` so that identical text in
 * different chats (or different roles) does not collide.
 *
 * @param chatId  Current chat/conversation id (may be null for a brand-new chat).
 * @param role    Message role ("user" | "assistant").
 * @param content Raw message content.
 */
export function computeFeedbackKey(
  chatId: string | null | undefined,
  role: "user" | "assistant",
  content: string
): string {
  const normalized = (content || "").trim();
  const seed = `${chatId || "nochat"}|${role}|${normalized}`;
  return `${STORAGE_PREFIX}${djb2(seed)}`;
}

/** Persist a feedback choice for the given key. */
export function saveFeedback(key: string, value: FeedbackValue): void {
  try {
    if (typeof window === "undefined") return;
    window.localStorage.setItem(key, value);
  } catch {
    /* storage unavailable (private mode / quota) — ignore */
  }
}

/** Read a previously persisted feedback choice for the given key. */
export function getFeedback(key: string): FeedbackValue | null {
  try {
    if (typeof window === "undefined") return null;
    const v = window.localStorage.getItem(key);
    return v === "positive" || v === "negative" ? v : null;
  } catch {
    return null;
  }
}

/** Remove a persisted feedback choice for the given key. */
export function clearFeedback(key: string): void {
  try {
    if (typeof window === "undefined") return;
    window.localStorage.removeItem(key);
  } catch {
    /* ignore */
  }
}
