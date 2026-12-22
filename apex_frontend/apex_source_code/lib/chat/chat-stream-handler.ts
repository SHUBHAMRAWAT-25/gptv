import type { Dispatch, MutableRefObject, SetStateAction } from "react";
import { parseChatStream, type ChatStreamChunk } from "@/lib/api/api-client";
import type { Message } from "@/features/chat/ChatArea";

/**
 * Apply one chunk from `parseChatStream` (agent SSE or legacy). Returns true when the stream should end.
 */
export function applyChatStreamChunk(
  chunk: ChatStreamChunk,
  assistantMessageId: string,
  setMessages: Dispatch<SetStateAction<Message[]>>,
  setIsLoading: (loading: boolean) => void,
  isSendingMessageRef: MutableRefObject<boolean>
): boolean {
  // Discriminate agent SSE chunks (must use strict true — legacy chunks omit `agent`).
  if ("agent" in chunk && (chunk as { agent?: boolean }).agent === true) {
    const ev = chunk as { agent: true; eventType: string; data: Record<string, unknown> };
    switch (ev.eventType) {
      case "token": {
        const t = String(ev.data.content ?? (ev.data as { raw?: string }).raw ?? "");
        if (t) {
          setMessages((prev) =>
            prev.map((msg) =>
              msg.id === assistantMessageId ? { ...msg, content: msg.content + t } : msg
            )
          );
        }
        break;
      }
      case "answer": {
        // Authoritative final text from the server. Replace the bubble body only
        // when it actually differs from what was already streamed — this avoids a
        // visual "jump" / needless re-render when the server's post-processed
        // answer is identical to the accumulated token deltas. When it differs
        // (stream cut short, or post-processing cleaned/expanded the text), the
        // authoritative text still wins.
        const t = String(ev.data.content ?? "").trim();
        if (!t) break;
        setMessages((prev) =>
          prev.map((msg) =>
            msg.id === assistantMessageId && msg.content.trim() !== t
              ? { ...msg, content: t }
              : msg
          )
        );
        break;
      }
      case "thinking": {
        const step = String(ev.data.step ?? "").trim();
        if (!step) break;
        setMessages((prev) =>
          prev.map((msg) => {
            if (msg.id !== assistantMessageId) return msg;
            const prevSteps = msg.thinkingSteps ?? [];
            const merged = [...prevSteps, step];
            const n = merged.length;
            // Drop accidental duplicate runs of the same sequence (e.g. sub-questions listed twice → 12 "steps").
            for (let k = Math.floor(n / 2); k >= 1; k--) {
              const tail = merged.slice(n - k);
              const before = merged.slice(n - 2 * k, n - k);
              if (
                tail.length === k &&
                before.length === k &&
                tail.every((v, i) => v === before[i])
              ) {
                return { ...msg, thinkingSteps: merged.slice(0, n - k) };
              }
            }
            return { ...msg, thinkingSteps: merged };
          })
        );
        break;
      }
      case "tool_start": {
        setMessages((prev) =>
          prev.map((msg) =>
            msg.id === assistantMessageId
              ? {
                  ...msg,
                  toolCalls: [
                    ...(msg.toolCalls ?? []),
                    {
                      tool: String(ev.data.tool ?? ""),
                      args: (ev.data.args as Record<string, unknown>) ?? {},
                    },
                  ],
                }
              : msg
          )
        );
        break;
      }
      case "tool_result": {
        setMessages((prev) =>
          prev.map((msg) => {
            if (msg.id !== assistantMessageId) return msg;
            const calls = [...(msg.toolCalls ?? [])];
            if (calls.length > 0) {
              calls[calls.length - 1] = {
                ...calls[calls.length - 1],
                result: String(ev.data.result ?? ""),
              };
            }
            return { ...msg, toolCalls: calls };
          })
        );
        break;
      }
      case "confidence": {
        setMessages((prev) =>
          prev.map((msg) =>
            msg.id === assistantMessageId
              ? {
                  ...msg,
                  confidence:
                    typeof ev.data.score === "number" ? ev.data.score : undefined,
                  unverified: (ev.data.unverified as string[] | undefined) ?? [],
                }
              : msg
          )
        );
        break;
      }
      case "followup": {
        const qs = (ev.data.questions as string[] | undefined) ?? [];
        setMessages((prev) =>
          prev.map((msg) =>
            msg.id === assistantMessageId ? { ...msg, followupQuestions: qs } : msg
          )
        );
        break;
      }
      case "artifact": {
        setMessages((prev) =>
          prev.map((msg) =>
            msg.id === assistantMessageId
              ? {
                  ...msg,
                  artifacts: [
                    ...(msg.artifacts ?? []),
                    {
                      type: ev.data.type as "excel" | "pdf" | "ppt",
                      filename: String(ev.data.filename ?? "file"),
                      downloadId: String(ev.data.download_id ?? ""),
                    },
                  ],
                }
              : msg
          )
        );
        break;
      }
      case "research_phase": {
        const ph = `${ev.data.phase ?? ""}: ${ev.data.message ?? ""}`;
        setMessages((prev) =>
          prev.map((msg) =>
            msg.id === assistantMessageId ? { ...msg, researchPhase: ph } : msg
          )
        );
        break;
      }
      case "keepalive": {
        // Backend SSE ping — keeps Next.js / proxy from timing out during long LLM work.
        break;
      }
      case "done": {
        setIsLoading(false);
        isSendingMessageRef.current = false;
        return true;
      }
      default:
        break;
    }
    return false;
  }

  const legacy = chunk as { content?: string; done?: boolean };
  if (legacy.content) {
    setMessages((prev) =>
      prev.map((msg) =>
        msg.id === assistantMessageId
          ? { ...msg, content: msg.content + legacy.content }
          : msg
      )
    );
  }
  if (legacy.done) {
    setIsLoading(false);
    isSendingMessageRef.current = false;
    return true;
  }
  return false;
}

/**
 * Read a chat stream from `parseChatStream` to the end, applying each chunk to the
 * assistant message. Calls `onChatId` when the stream announces the chat id.
 * Returns true when a chunk ended the stream early (the caller should stop), false
 * when the stream simply ran out.
 */
export async function consumeChatStream(
  stream: ReadableStream<Uint8Array>,
  assistantMessageId: string,
  setMessages: Dispatch<SetStateAction<Message[]>>,
  setIsLoading: (loading: boolean) => void,
  isSendingMessageRef: MutableRefObject<boolean>,
  onChatId: (chatId: string) => void
): Promise<boolean> {
  for await (const chunk of parseChatStream(stream)) {
    if ("agent" in chunk && chunk.agent) {
      const ev = chunk as { agent: true; eventType: string; data: Record<string, unknown> };
      if (ev.eventType === "start" && ev.data.chat_id) {
        onChatId(ev.data.chat_id as string);
      }
    } else {
      const legacy = chunk as { type?: string; chat_id?: string };
      if (legacy.type === "start" && legacy.chat_id) {
        onChatId(legacy.chat_id);
      }
    }
    const ended = applyChatStreamChunk(chunk, assistantMessageId, setMessages, setIsLoading, isSendingMessageRef);
    if (ended) return true;
  }
  return false;
}
