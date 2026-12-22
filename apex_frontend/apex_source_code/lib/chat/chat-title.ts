/**
 * Sidebar chat titles: LLM-backed suggestion + local heuristics when offline.
 */
import type { Message } from "@/features/chat/ChatArea";
import { getJWTToken } from "@/lib/api/api-client";
import { getSessionId } from "@/lib/api/api-client-helpers";

/** Client sends `[Attached: …]`; Python may append `[User has attached/uploaded these files: …]`. */
const ATTACHMENT_RE = /\[Attached:.*?\]/g;
const USER_UPLOADED_FILES_RE = /\[User has attached\/uploaded these files:.*?\]/g;

/** Strip attachment markers for previews / titles (used by WelcomeScreen) and chat export. */
export function stripAttachments(content: string): string {
  return content
    .replace(USER_UPLOADED_FILES_RE, "")
    .replace(ATTACHMENT_RE, "")
    .replace(/\s+/g, " ")
    .trim();
}

/** Short greetings / filler — prefer assistant or later user content for title. */
function isGreetingOnly(text: string): boolean {
  const t = stripAttachments(text)
    .replace(/[!?.。]+$/g, "")
    .trim();
  if (t.length > 40) return false;
  return /^(hi|hello|hey|hii|yo|sup|good\s+(morning|afternoon|evening)|namaste|hola|thanks|thank\s+you|ok|okay|k)$/i.test(
    t
  );
}

/**
 * Fast local title when LLM is unavailable — better than first 50 chars of "Hi".
 */
export function heuristicSidebarTitle(messages: Message[]): string {
  const users = messages.filter((m) => m.role === "user");
  const assistants = messages.filter((m) => m.role === "assistant");
  const firstUser = users[0] ? stripAttachments(users[0].content || "") : "";
  const firstAsst = assistants[0] ? stripAttachments(assistants[0].content || "") : "";

  if (firstUser && !isGreetingOnly(firstUser)) {
    const t = firstUser.length > 56 ? `${firstUser.slice(0, 53)}…` : firstUser;
    return t || "New Chat";
  }

  if (firstAsst) {
    const sentence = firstAsst.split(/[.!?\n]/)[0]?.trim() || firstAsst;
    const t = sentence.length > 56 ? `${sentence.slice(0, 53)}…` : sentence;
    return t || "New Chat";
  }

  if (firstUser) {
    const t = firstUser.length > 56 ? `${firstUser.slice(0, 53)}…` : firstUser;
    return t || "New Chat";
  }

  return "New Chat";
}

/** True if the stored title is too generic to skip re-suggesting on reload. */
export function isWeakSidebarTitle(title: string | null | undefined): boolean {
  const t = (title ?? "").trim().toLowerCase();
  if (t.length === 0) return true;
  if (t.length >= 48) return false;
  return /^(hi|hello|hey|hii|yo|new chat|chat|ok|okay|k|thanks|thank you)[!.?\s]*$/i.test(
    t
  );
}

/**
 * One LLM call via Next.js → backend; returns null on failure.
 */
export async function fetchSuggestedChatTitle(messages: Message[]): Promise<string | null> {
  const payload = messages.map((m) => ({
    role: m.role,
    content: typeof m.content === "string" ? m.content : "",
  }));

  const jwtToken = await getJWTToken();
  const headers: HeadersInit = {
    "Content-Type": "application/json",
    "X-Session-Id": getSessionId(),
  };
  if (jwtToken) {
    headers.Authorization = `Bearer ${jwtToken}`;
  }

  try {
    const res = await fetch("/api/conversations/suggest-title", {
      method: "POST",
      headers,
      body: JSON.stringify({ messages: payload }),
    });
    const data = (await res.json().catch(() => null)) as {
      success?: boolean;
      title?: string;
      message?: string;
    } | null;
    if (!res.ok || !data?.success || !data.title) {
      return null;
    }
    const t = String(data.title).trim();
    return t.length > 0 ? t : null;
  } catch {
    return null;
  }
}
