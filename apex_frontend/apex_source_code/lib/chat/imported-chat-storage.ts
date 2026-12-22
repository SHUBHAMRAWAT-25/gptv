"use client";

import type { Message } from "@/features/chat/ChatArea";

const STORAGE_KEY = "apex_imported_chats_v1";
export const IMPORTED_ID_PREFIX = "imported_";

export interface ImportedChat {
  id: string;
  originalChatId: string;
  title: string;
  importedAt: string;
  exportedAt: string;
  messages: Message[];
  starred?: boolean;
}

// Shape of a file produced by buildJsonExport (v1 or v2)
export interface ApexChatExport {
  version: 1 | 2;
  appId?: string;
  exportedAt: string;
  chatId: string;
  title: string;
  messageCount: number;
  messages: Array<{
    id?: string;
    role: "user" | "assistant";
    content: string;
    attachmentFileIds?: string[];
    attachmentFileNames?: string[];
    thinkingSteps?: string[];
    toolCalls?: unknown[];
    artifacts?: unknown[];
  }>;
}

function readAll(): ImportedChat[] {
  if (typeof window === "undefined") return [];
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) return [];
    return JSON.parse(raw) as ImportedChat[];
  } catch {
    return [];
  }
}

function writeAll(chats: ImportedChat[]): void {
  if (typeof window === "undefined") return;
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(chats));
  } catch (e) {
    console.warn("[ImportedChats] localStorage write failed:", e);
  }
}

export function getImportedChats(): ImportedChat[] {
  return readAll();
}

export function saveImportedChat(chat: ImportedChat): void {
  const all = readAll();
  const idx = all.findIndex((c) => c.id === chat.id);
  if (idx >= 0) {
    all[idx] = chat;
  } else {
    all.unshift(chat);
  }
  writeAll(all);
}

export function getImportedChatById(id: string): ImportedChat | null {
  return readAll().find((c) => c.id === id) ?? null;
}

export function deleteImportedChat(id: string): void {
  writeAll(readAll().filter((c) => c.id !== id));
}

export function setImportedChatStarred(id: string, starred: boolean): void {
  const all = readAll();
  const idx = all.findIndex((c) => c.id === id);
  if (idx < 0) return;
  all[idx] = { ...all[idx], starred };
  writeAll(all);
}

export function renameImportedChat(id: string, title: string): void {
  const trimmed = title.trim();
  if (!trimmed) return;
  const all = readAll();
  const idx = all.findIndex((c) => c.id === id);
  if (idx < 0) return;
  all[idx] = { ...all[idx], title: trimmed };
  writeAll(all);
}

export function isImportedId(id: string): boolean {
  return id.startsWith(IMPORTED_ID_PREFIX);
}

export function generateImportedId(): string {
  return `${IMPORTED_ID_PREFIX}${Date.now()}_${Math.random().toString(36).slice(2, 8)}`;
}

/** Validate and parse an exported Apex chat JSON string. Throws with a user-readable message on any problem. */
export function parseExportFile(raw: string): ApexChatExport {
  let parsed: unknown;
  try {
    parsed = JSON.parse(raw);
  } catch {
    throw new Error("Invalid file: not valid JSON.");
  }

  if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) {
    throw new Error("Invalid file: expected a JSON object.");
  }

  const obj = parsed as Record<string, unknown>;

  if (!("version" in obj)) {
    throw new Error("Invalid file: missing 'version' field. Is this an Apex chat export?");
  }
  if (obj.version !== 1 && obj.version !== 2) {
    throw new Error(`Unsupported export version '${obj.version}'. Expected 1 or 2.`);
  }
  if (typeof obj.title !== "string" || !obj.title.trim()) {
    throw new Error("Invalid file: missing or empty 'title'.");
  }
  if (!Array.isArray(obj.messages) || obj.messages.length === 0) {
    throw new Error("Invalid file: 'messages' must be a non-empty array.");
  }
  if (typeof obj.exportedAt !== "string") {
    throw new Error("Invalid file: missing 'exportedAt' timestamp.");
  }

  for (const [i, m] of (obj.messages as unknown[]).entries()) {
    if (typeof m !== "object" || m === null) {
      throw new Error(`Message at index ${i} is not an object.`);
    }
    const msg = m as Record<string, unknown>;
    if (msg.role !== "user" && msg.role !== "assistant") {
      throw new Error(`Message at index ${i}: role must be 'user' or 'assistant', got '${msg.role}'.`);
    }
    if (typeof msg.content !== "string") {
      throw new Error(`Message at index ${i}: 'content' must be a string.`);
    }
  }

  return obj as unknown as ApexChatExport;
}

/** Convert a parsed export into an ImportedChat ready to persist. */
export function exportToImportedChat(exported: ApexChatExport): ImportedChat {
  const messages: Message[] = exported.messages
    .filter((m) => m.role === "user" || m.role === "assistant")
    .map((m, i) => ({
      id: m.id ?? `imported-${i}`,
      role: m.role,
      content: m.content,
      ...(m.attachmentFileIds?.length ? { attachmentFileIds: m.attachmentFileIds } : {}),
      ...(m.attachmentFileNames?.length ? { attachmentFileNames: m.attachmentFileNames } : {}),
      ...(m.thinkingSteps?.length ? { thinkingSteps: m.thinkingSteps } : {}),
      ...(m.toolCalls?.length ? { toolCalls: m.toolCalls as Message["toolCalls"] } : {}),
      ...(m.artifacts?.length ? { artifacts: m.artifacts as Message["artifacts"] } : {}),
    }));

  return {
    id: generateImportedId(),
    originalChatId: exported.chatId ?? "",
    title: exported.title.trim() || "Imported Chat",
    importedAt: new Date().toISOString(),
    exportedAt: exported.exportedAt,
    messages,
  };
}

/** Return a plain object compatible with the ChatSession shape used by the sidebar. */
export function importedChatToSession(chat: ImportedChat) {
  const firstUser = chat.messages.find((m) => m.role === "user");
  return {
    id: chat.id,
    title: chat.title,
    preview: (firstUser?.content ?? "Imported chat").slice(0, 80),
    messages: chat.messages,
    timestamp: new Date(chat.importedAt).toLocaleString("en-US", {
      month: "short",
      day: "numeric",
      hour: "numeric",
      minute: "2-digit",
      hour12: true,
    }),
    starred: Boolean(chat.starred),
    sessionId: null as string | null,
    isImported: true as const,
  };
}
