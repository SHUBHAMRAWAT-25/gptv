import type { Message } from "@/features/chat/ChatArea";

/**
 * Stable fingerprint of the current thread for "did real content change?"
 * Used to avoid bumping Redis last_modified_time on metadata-only saves (e.g. after loading history).
 */
export function messageThreadFingerprint(messages: Message[]): string {
  if (!messages.length) {
    return "";
  }
  const parts: string[] = [];
  let total = 0;
  const cap = 12000;
  for (let i = 0; i < messages.length; i++) {
    const m = messages[i];
    const c = m.content ?? "";
    const body = i === messages.length - 1 ? c : c.slice(0, 160);
    const s = `${m.role}:${body.length}:${body}`;
    if (total + s.length > cap) {
      break;
    }
    parts.push(s);
    total += s.length;
  }
  return `${messages.length}\x1e${parts.join("\x1e")}`;
}
