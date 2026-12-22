// Chat storage utility for managing multiple chats
// Now uses backend API instead of localStorage
import { Message } from "@/features/chat/ChatArea";
import { Conversation, getJWTToken } from "@/lib/api/api-client";
import { getLoginId as getLoginId, getSessionId } from "@/lib/api/api-client-helpers";
import { formatTimestamp } from "@/lib/utils";
import {
  deleteImportedChat,
  getImportedChats,
  getImportedChatById,
  importedChatToSession,
  isImportedId,
  renameImportedChat,
  setImportedChatStarred,
} from "@/lib/chat/imported-chat-storage";

/** Strips a client-appended error suffix that was persisted in Redis on stream failure. */
const APEX_HIGH_TRAFFIC_SUFFIX =
  "\n\n[We are currently experiencing high traffic. Please try again shortly.]";

/** Alternative high traffic message patterns */
const HIGH_TRAFFIC_PATTERNS = [
  "\n\n[We are currently experiencing high traffic. Please try again shortly.]",
  "\n\nWe are currently experiencing high traffic. Please try again shortly.",
  "\n\n[Service temporarily unavailable. Please try again later.]",
  "\n\n[Chat service is currently busy. Please try again shortly.]"
];

/**
 * Strips the high traffic error suffix from content.
 * Only strips if the content actually contains this suffix and it appears to be an error message.
 * Does not strip if the backend is working normally.
 */
function stripHighTrafficErrorSuffix(content: string): string {
  if (!content || typeof content !== 'string') {
    return content;
  }

  // Check for exact suffix match first
  if (content.endsWith(APEX_HIGH_TRAFFIC_SUFFIX) && content.length > APEX_HIGH_TRAFFIC_SUFFIX.length) {
    const contentWithoutSuffix = content.slice(0, -APEX_HIGH_TRAFFIC_SUFFIX.length);
    if (contentWithoutSuffix.trim().length > 0) {
      return contentWithoutSuffix;
    }
  }

  // Check for alternative patterns
  for (const pattern of HIGH_TRAFFIC_PATTERNS) {
    if (content.endsWith(pattern) && content.length > pattern.length) {
      const contentWithoutSuffix = content.slice(0, -pattern.length);
      if (contentWithoutSuffix.trim().length > 0) {
        return contentWithoutSuffix;
      }
    }
  }

  // Check if content contains high traffic message in the middle (not just at the end)
  const contentLower = content.toLowerCase();
  if (contentLower.includes('high traffic') || contentLower.includes('service busy')) {
    // Try to extract the meaningful part before the error message
    const parts = content.split(/\n\[/);
    if (parts.length > 1) {
      return parts[0].trim();
    }
  }

  return content;
}

/** `X-Session-Id` lets Next mint a backend JWT when `APEX_JWT_BYPASS=1`; otherwise Bearer is used. */
function conversationAuthHeaders(
  jwtToken: string | null,
  extra?: HeadersInit
): HeadersInit {
  const h: HeadersInit = { ...extra, "X-Session-Id": getSessionId() };
  if (jwtToken) {
    h["Authorization"] = `Bearer ${jwtToken}`;
  }
  return h;
}

export interface ChatSession {
  id: string;
  title: string;
  preview: string;
  messages: Message[];
  timestamp: string;
  starred?: boolean;
  sessionId?: string | null;
  isImported?: boolean;
}

/** Backend may send `last_updated` and/or `last_modified_time` (seconds or ms). */
function conversationUpdatedUnix(conv: Conversation): number {
  const raw = conv.last_updated ?? conv.last_modified_time ?? null;
  if (raw == null || raw === 0) {
    return 0;
  }
  const n = Number(raw);
  if (!Number.isFinite(n) || n <= 0) {
    return 0;
  }
  // Same rule as formatTimestamp: < 1e12 → seconds
  return n < 1e12 ? n * 1000 : n;
}

export function parseConversationStarred(value: unknown): boolean {
  if (value === true || value === 1) return true;
  if (typeof value === "string") {
    return ["1", "true", "yes"].includes(value.toLowerCase());
  }
  return false;
}

function convertConversationToChatSession(conv: Conversation): ChatSession {
  // Map backend Conversation to ChatSession
  // name is used for both title and preview as specified
  const name = conv.name || conv.title || "New Chat";
  const tsMs = conversationUpdatedUnix(conv);
  const timestamp = tsMs ? formatTimestamp(tsMs) : "";
  return {
    id: conv.chat_id || conv.converse_id || "",
    title: name,
    preview: conv.last_message, // Use name for preview as well
    messages: [], // Messages need to be loaded separately or from a different endpoint
    timestamp: timestamp, // Convert Unix timestamp to readable format
    starred: parseConversationStarred(conv.starred),
    sessionId: conv.session_id || null, // Preserve session_id from API response
  };
}

function convertChatSessionToConversation(chat: ChatSession): Conversation {
  return {
    converse_id: chat.id || null,
    name: chat.title || null,
    last_modified_time: chat.timestamp 
      ? new Date(chat.timestamp).getTime()
      : Date.now(),
    login_id: null, // Will be set by API client
    session_id: null, // Will be set by API client
  };
}

export async function getChats(toolId?: string): Promise<ChatSession[]> {
  const loginId = await getLoginId();
  if (!loginId) {
    return [];
  }
  const sessionId = getSessionId();

  // Get JWT token for authentication
  const jwtToken = await getJWTToken();
  const headers = conversationAuthHeaders(jwtToken);

  // Add toolId as query parameter if provided
  const url = `/api/conversations?user=${encodeURIComponent(loginId)}&sessionId=${encodeURIComponent(sessionId)}&tool_id=${encodeURIComponent(toolId)}`

  const response = await fetch(url, {
    method: 'GET',
    headers,
  });

  
  if (!response.ok) {
    const errorText = await response.text().catch(() => "");
    console.error("Error response text:", errorText);
    throw new Error(`Failed to fetch conversations: ${response.status} ${errorText}`);
  }
  
  const result = await response.json();

  
  if (!result.success) {
    console.error("API returned success: false, message:", result.message);
    throw new Error(result.message || "Failed to fetch conversations");
  }
  
  const conversations = result.data || [];
  
  
  // Sort by most recently updated (backend may only set last_updated or last_modified_time)
  const sortedConversations = [...conversations].sort((a, b) => {
    const timeA = conversationUpdatedUnix(a);
    const timeB = conversationUpdatedUnix(b);
    return timeB - timeA; // Descending order (latest first)
  });
  
  // Convert sorted conversations to ChatSession format
  const backendSessions = sortedConversations.map(convertConversationToChatSession);

  // Merge locally-stored imported chats (newest import first)
  const importedSessions: ChatSession[] = getImportedChats()
    .sort((a, b) => new Date(b.importedAt).getTime() - new Date(a.importedAt).getTime())
    .map(importedChatToSession);

  return [...backendSessions, ...importedSessions];
}

export type SaveChatOptions = {
  /**
   * When true (default), Redis updates last_modified_time so the thread moves to top of Recent Chats.
   * When false, metadata still saves but ordering timestamp is preserved (no ghost "activity" on reload).
   */
  bumpActivity?: boolean;
  /**
   * Tool ID for routing conversations to the correct backend.
   * Use 'helpdesk_qa' for NSE Helpdesk conversations to ensure they are stored separately.
   */
  toolId?: string;
};

export async function saveChat(chat: ChatSession, options?: SaveChatOptions): Promise<void> {
  const loginId = await getLoginId();
  if (!loginId) {
    throw new Error("Not authenticated: missing login id");
  }
  /** Must match the session_id sent with /api/chat so Redis save can attach session history. */
  const sessionId = chat.sessionId || getSessionId();

  const jwtToken = await getJWTToken();
  const headers = conversationAuthHeaders(jwtToken, {
    "Content-Type": "application/json",
  });

  const bumpActivity = options?.bumpActivity !== false;
  const toolId = options?.toolId;

  const response = await fetch('/api/conversations', {
    method: 'POST',
    headers,
    body: JSON.stringify({
      conversationId: chat.id || null,
      name: chat.title || null,
      /** Unix seconds — only sent when bumping activity */
      ...(bumpActivity ? { lastModifiedTime: Date.now() / 1000 } : {}),
      bumpActivity,
      loginId,
      sessionId,
      /** Tool ID for routing to correct backend (helpdesk_qa for Helpdesk) */
      ...(toolId ? { toolId } : {}),
      ...(chat.starred !== undefined ? { starred: chat.starred } : {}),
    }),
  });
  
  if (!response.ok) {
    const errorText = await response.text().catch(() => "");
    throw new Error(`Failed to save conversation: ${response.status} ${errorText}`);
  }
  
  const result = await response.json();
  if (!result.success) {
    throw new Error(result.message || "Failed to save conversation");
  }
}

export async function renameChat(
  chatId: string,
  title: string,
  toolId: string = "chatbot"
): Promise<void> {
  const trimmed = title.trim();
  if (!trimmed) {
    throw new Error("Title cannot be empty");
  }
  if (isImportedId(chatId)) {
    renameImportedChat(chatId, trimmed);
    return;
  }
  const loginId = await getLoginId();
  if (!loginId) {
    throw new Error("Not authenticated: missing login id");
  }
  const jwtToken = await getJWTToken();
  const headers = conversationAuthHeaders(jwtToken, {
    "Content-Type": "application/json",
  });
  const response = await fetch(
    `/api/conversations/${encodeURIComponent(chatId)}`,
    {
      method: "PATCH",
      headers,
      body: JSON.stringify({ loginId, name: trimmed, toolId }),
    }
  );
  if (!response.ok) {
    const errorText = await response.text().catch(() => "");
    throw new Error(`Failed to rename conversation: ${response.status} ${errorText}`);
  }
  const result = await response.json();
  if (!result.success) {
    throw new Error(result.message || "Failed to rename conversation");
  }
}

export async function setChatStarred(
  chatId: string,
  starred: boolean,
  toolId: string = "chatbot"
): Promise<void> {
  if (isImportedId(chatId)) {
    setImportedChatStarred(chatId, starred);
    return;
  }
  const loginId = await getLoginId();
  if (!loginId) {
    throw new Error("Not authenticated: missing login id");
  }
  const jwtToken = await getJWTToken();
  const headers = conversationAuthHeaders(jwtToken, {
    "Content-Type": "application/json",
  });
  const response = await fetch(
    `/api/conversations/${encodeURIComponent(chatId)}`,
    {
      method: "PATCH",
      headers,
      body: JSON.stringify({ loginId, starred, toolId }),
    }
  );
  if (!response.ok) {
    const errorText = await response.text().catch(() => "");
    throw new Error(`Failed to update saved state: ${response.status} ${errorText}`);
  }
  const result = await response.json();
  if (!result.success) {
    throw new Error(result.message || "Failed to update saved state");
  }
}

export async function getChatById(id: string, tool_id: string): Promise<ChatSession | null> {
  // Serve imported chats from localStorage — no backend call needed
  if (isImportedId(id)) {
    const imported = getImportedChatById(id);
    if (!imported) return null;
    return importedChatToSession(imported);
  }

  try {
    const loginId = await getLoginId();
    if (!loginId) {
      return null;
    }
    const sessionId = getSessionId();
    

    // Load conversation messages from the Next.js API route
    // const apiUrl = `/api/conversations/${id}?loginId=${encodeURIComponent(loginId)}&sessionId=${encodeURIComponent(sessionId)}`;
    const apiUrl = `/api/conversations/${encodeURIComponent(id)}?loginId=${encodeURIComponent(loginId)}&sessionId=${encodeURIComponent(sessionId)}&tool_id=${encodeURIComponent(tool_id)}`;
    // Get JWT token for authentication
    const jwtToken = await getJWTToken();
    const headers = conversationAuthHeaders(jwtToken);

    const response = await fetch(apiUrl, {
      method: 'GET',
      headers,
    });
    
   
    
    if (!response.ok) {
      if (response.status === 404) {
  
        return null;
      }
      const errorText = await response.text().catch(() => "");
      console.error("Error response:", errorText);
      throw new Error(`Failed to load conversation: ${response.status} ${errorText}`);
    }
    
    const result = await response.json();

    
    if (!result.success) {
      console.error("API returned success: false, message:", result.message);
      throw new Error(result.message || "Failed to load conversation");
    }

    // Backend GET /conversations/{id} returns { messages: [...] }; Redis rows use { role, text }.
    // POST /load-conversation returns a raw array. Normalize both.
    const rawData = result.data;
    let apiMessages: unknown[] = [];
    if (Array.isArray(rawData)) {
      apiMessages = rawData;
    } else if (rawData && typeof rawData === "object" && Array.isArray((rawData as { messages?: unknown }).messages)) {
      apiMessages = (rawData as { messages: unknown[] }).messages;
    }

    // Filter out system messages and convert to Message format
    const messages: Message[] = [];
    apiMessages.forEach((raw, index) => {
      const apiMsg = raw as {
        role?: string;
        content?: string;
        text?: string;
        timestamp?: number | string;
        time_stamp?: number;
        message_id?: string;
      };
      const role = (apiMsg.role || "").toLowerCase();
      if (role === "system") {
        return;
      }
      if (role !== "user" && role !== "assistant") {
        return;
      }
      let content = typeof apiMsg.content === "string" && apiMsg.content.length > 0
        ? apiMsg.content
        : typeof apiMsg.text === "string"
          ? apiMsg.text
          : "";

      // Strip high traffic suffix if present
      // This handles cases where the backend returns this message in error responses
      content = stripHighTrafficErrorSuffix(content);
      const id = String(
        apiMsg.timestamp ??
          apiMsg.time_stamp ??
          apiMsg.message_id ??
          `loaded-${index}`
      );
      messages.push({
        id,
        role: role as "user" | "assistant",
        content,
      });
    });
    

    
    // Get conversation name, sessionId, and timestamp from list-conversations to find the conversation by ID
    // Only call if we have messages (to avoid unnecessary API call for empty conversations)
    let conversationName = "New Chat";
    let conversationSessionId: string | null = null;
    let conversationTimestamp = "";
    let conversationStarred = false;
    
    // Use first user message as default title (more efficient than API call)
    const firstUserMessage = messages.find(m => m.role === "user");
    if (firstUserMessage) {
      conversationName = firstUserMessage.content.replace(/\[Attached:.*?\]/g, "").substring(0, 50).trim() || "New Chat";
    }
    
    // Only fetch from list-conversations if we need the sessionId (and messages exist)
    // This reduces API calls since we already have a good title from the first message
    if (messages.length > 0) {
      try {
        // Get JWT token for authentication
        const listJwtToken = await getJWTToken();
        const listHeaders = conversationAuthHeaders(listJwtToken);

        const listResponse = await fetch(
          `/api/conversations?user=${encodeURIComponent(loginId)}&tool_id=${encodeURIComponent(tool_id)}&sessionId=${encodeURIComponent(sessionId)}`,
          {
            method: "GET",
            headers: listHeaders,
          }
        );
        
        if (listResponse.ok) {
          const listResult = await listResponse.json();
          if (listResult.success && Array.isArray(listResult.data)) {
            const conversation = listResult.data.find(
              (conv: Conversation) => conv.chat_id === id || conv.converse_id === id
            );
            if (conversation) {
              // Prefer list metadata title/name when present
              const metaTitle = conversation.title || conversation.name;
              if (metaTitle && metaTitle !== "New Chat" && metaTitle !== "*") {
                conversationName = metaTitle;
              }
              // Extract and preserve the session_id from the conversation
              conversationSessionId = conversation.session_id || null;
              // Extract and convert the timestamp from the conversation
              conversationTimestamp = formatTimestamp(
                conversationUpdatedUnix(conversation) || undefined
              );
              conversationStarred = parseConversationStarred(conversation.starred);
            }
          }
        }
      } catch (error) {
        console.warn("Could not fetch conversation metadata, using message-based title:", error);
        // We already have a good fallback title from the first message, so this is fine
      }
    }
    
    // Create ChatSession with loaded messages, preserved sessionId, and timestamp
    const chatSession = {
      id: id,
      title: conversationName,
      preview: conversationName,
      messages: messages,
      timestamp: conversationTimestamp,
      starred: conversationStarred,
      sessionId: conversationSessionId, // Preserve the sessionId from the conversation
    };
    

    
    return chatSession;
  } catch (error) {
    console.error("=== Error in getChatById ===");
    console.error("Error loading chat by ID:", error);
    console.error("Error details:", error instanceof Error ? error.message : String(error));
    if (error instanceof Error && (error.message.includes("404") || error.message.includes("Failed to load conversation"))) {
      return null;
    }
    throw error;
  }
}

export async function deleteChat(id: string, toolId?: string): Promise<void> {
  if (isImportedId(id)) {
    deleteImportedChat(id);
    return;
  }
  const loginId = await getLoginId();
  if (!loginId) {
    throw new Error("Not authenticated: missing login id");
  }
  const sessionId = getSessionId();
  
  // Get JWT token for authentication
  const jwtToken = await getJWTToken();
  const headers = conversationAuthHeaders(jwtToken);

  const url = toolId
    ? `/api/conversations/${id}?loginId=${encodeURIComponent(loginId)}&sessionId=${encodeURIComponent(sessionId)}&tool_id=${encodeURIComponent(toolId)}`
    : `/api/conversations/${id}?loginId=${encodeURIComponent(loginId)}&sessionId=${encodeURIComponent(sessionId)}`;

  const response = await fetch(url, {
    method: 'DELETE',
    headers,
  });
  
  if (!response.ok) {
    const errorText = await response.text().catch(() => "");
    throw new Error(`Failed to delete conversation: ${response.status} ${errorText}`);
  }
  
  const result = await response.json();
  if (!result.success) {
    throw new Error(result.message || "Failed to delete conversation");
  }
}

export async function createNewChat(): Promise<ChatSession> {
  const newChat: ChatSession = {
    id: Date.now().toString(),
    title: "New Chat",
    preview: "",
    messages: [],
    timestamp: new Date().toLocaleTimeString("en-US", {
      hour: "numeric",
      minute: "2-digit",
      hour12: true,
    }),
    starred: false,
  };

  // // Save the new chat to the backend
  // try {
  //   await saveChat(newChat);
  // } catch (error) {
  //   console.error("Failed to create new chat in API:", error);
  // }

  // remove save chat api 

  return newChat;
}

