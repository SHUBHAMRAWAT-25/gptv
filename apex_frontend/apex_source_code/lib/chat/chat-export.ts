import type { Message } from "@/features/chat/ChatArea";
import { stripAttachments } from "@/lib/chat/chat-title";

function bodyForExport(content: string): string {
  return stripAttachments(content).trim();
}

export function sanitizeExportFilenameBase(title: string, fallbackId: string): string {
  const base = (title || fallbackId)
    .replace(/[<>:"/\\|?*\x00-\x1F]/g, "_")
    .replace(/\s+/g, " ")
    .trim()
    .slice(0, 80);
  return base || "conversation";
}

export function buildMarkdownExport(
  title: string,
  messages: Message[],
  exportedAt: Date
): string {
  const lines: string[] = [
    `# ${title || "Chat"}`,
    "",
    `*Exported ${exportedAt.toLocaleString()}*`,
    "",
  ];
  for (const m of messages) {
    if (m.role !== "user" && m.role !== "assistant") continue;
    const body = bodyForExport(m.content);
    if (!body) continue;
    if (m.role === "user") {
      lines.push("## You", "", body, "");
    } else {
      lines.push("## Assistant", "", body, "");
    }
  }
  return lines.join("\n").trimEnd() + "\n";
}

export function buildPlainTextExport(
  title: string,
  messages: Message[],
  exportedAt: Date
): string {
  const lines: string[] = [
    title || "Chat",
    "—".repeat(Math.min(60, (title || "Chat").length + 4)),
    `Exported: ${exportedAt.toLocaleString()}`,
    "",
  ];
  for (const m of messages) {
    if (m.role !== "user" && m.role !== "assistant") continue;
    const body = bodyForExport(m.content);
    if (!body) continue;
    const label = m.role === "user" ? "You" : "Assistant";
    lines.push(`[${label}]`, body, "");
  }
  return lines.join("\n").trimEnd() + "\n";
}

export function buildJsonExport(
  title: string,
  messages: Message[],
  exportedAt: string,
  chatId: string
): string {
  const entries = messages
    .filter((m) => m.role === "user" || m.role === "assistant")
    .map((m) => {
      const body = bodyForExport(m.content);
      if (!body) return null;
      const entry: Record<string, unknown> = { id: m.id, role: m.role, content: body };
      if (m.attachmentFileIds?.length) entry.attachmentFileIds = m.attachmentFileIds;
      if (m.attachmentFileNames?.length) entry.attachmentFileNames = m.attachmentFileNames;
      if (m.thinkingSteps?.length) entry.thinkingSteps = m.thinkingSteps;
      if (m.toolCalls?.length) entry.toolCalls = m.toolCalls;
      if (m.artifacts?.length) entry.artifacts = m.artifacts;
      return entry;
    })
    .filter((e): e is Record<string, unknown> => e !== null);

  return JSON.stringify(
    {
      version: 2,
      appId: "apex-nsegpt",
      exportedAt,
      chatId,
      title: title || "Chat",
      messageCount: entries.length,
      messages: entries,
    },
    null,
    2
  );
}

export function downloadTextFile(filename: string, text: string, mime = "text/plain") {
  const blob = new Blob([text], { type: `${mime};charset=utf-8` });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.rel = "noopener";
  a.click();
  URL.revokeObjectURL(url);
}

export async function copyTextToClipboard(text: string) {
  if (typeof navigator === "undefined" || !navigator.clipboard?.writeText) {
    throw new Error("Clipboard not available");
  }
  await navigator.clipboard.writeText(text);
}
