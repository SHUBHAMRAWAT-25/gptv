import { randomUUID } from "crypto";

const GROQ_URL =
  process.env.GROQ_API_URL ?? "https://api.groq.com/openai/v1/chat/completions";

/** Groq may return 413 if the JSON body is too large; cap one user turn. */
const GROQ_MAX_USER_MESSAGE_CHARS =
  Number(process.env.GROQ_MAX_USER_MESSAGE_CHARS) || 32_000;

/** Default model — override via GROQ_DEFAULT_MODEL env var. */
export const DEFAULT_GROQ_MODEL =
  process.env.GROQ_DEFAULT_MODEL ?? "llama-3.3-70b-versatile";

function truncateForGroqPayload(text: string, maxChars: number): string {
  if (text.length <= maxChars) return text;
  return `${text.slice(0, maxChars)}\n\n... [truncated for Groq request size limit]`;
}

function encodeSse(event: string, data: Record<string, unknown>): string {
  return `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`;
}

const DEFAULT_FOLLOWUPS = [
  "Can you go deeper on one aspect of this?",
  "What are the main recent changes or debates around this topic?",
  "What should I read or watch next to learn more?",
];

/** Parse follow-up lines from Groq; pad with defaults so the UI always gets 3. */
function parseFollowupLines(raw: string): string[] {
  const lines = raw
    .split("\n")
    .map((l) => l.trim().replace(/^[\d\-\.\)\*\s•]+/, "").trim())
    .filter((l) => l.length >= 8);
  if (lines.length >= 3) return lines.slice(0, 3);
  const out = [...lines];
  for (const f of DEFAULT_FOLLOWUPS) {
    if (out.length >= 3) break;
    if (!out.includes(f)) out.push(f);
  }
  return out.slice(0, 3);
}

/**
 * Second Groq call to suggest follow-ups — matches Python backend behaviour for the same SSE shape.
 */
async function fetchFollowupQuestions(
  apiKey: string,
  model: string,
  userMessage: string,
  assistantText: string
): Promise<string[]> {
  if (!assistantText.trim()) {
    return [...DEFAULT_FOLLOWUPS];
  }
  try {
    const response = await fetch(GROQ_URL, {
      method: "POST",
      headers: {
        Authorization: `Bearer ${apiKey}`,
        "Content-Type": "application/json",
      },
      body: JSON.stringify({
        model,
        messages: [
          {
            role: "system",
            content:
              "Suggest exactly 3 natural follow-up questions the user might ask next. Output only the questions, one per line. Each line must be a full sentence or question.",
          },
          {
            role: "user",
            content: `User asked: ${userMessage.slice(0, 2000)}\nAssistant answer (excerpt): ${assistantText.slice(0, 2000)}\n\nSuggest 3 follow-up questions:`,
          },
        ],
        temperature: 0.3,
        max_tokens: 220,
        stream: false,
      }),
    });
    if (!response.ok) {
      return [...DEFAULT_FOLLOWUPS];
    }
    const data = (await response.json()) as {
      choices?: Array<{ message?: { content?: string } }>;
    };
    const text = data.choices?.[0]?.message?.content?.trim() ?? "";
    return parseFollowupLines(text);
  } catch {
    return [...DEFAULT_FOLLOWUPS];
  }
}

export type GroqChatMessage = {
  role: "user" | "assistant";
  content: string;
};

export type GroqChatParams = {
  /** Tried in order on 429 / 401 / 403 until one succeeds. */
  apiKeys: string[];
  model: string;
  messageText: string;
  conversationId?: string;
  toolId?: string;
  departmentQa?: string[];
  /** Extra system instructions from UI bubble (email, PDF summary, etc.) */
  intentHint?: string | null;
  /** Prior turns so follow-ups like "tell me more" keep context (Groq has no server session). */
  conversationHistory?: GroqChatMessage[];
};

/** Cap total history + latest user text so Groq requests stay under limits. */
const GROQ_MAX_HISTORY_MESSAGES =
  Number(process.env.GROQ_MAX_HISTORY_MESSAGES) || 40;
const GROQ_MAX_COMBINED_CHARS =
  Number(process.env.GROQ_MAX_COMBINED_CHARS) || 100_000;

function clipHistory(
  history: GroqChatMessage[] | undefined,
  latestUserText: string
): GroqChatMessage[] {
  if (!history?.length) return [];
  const trimmed = history.slice(-GROQ_MAX_HISTORY_MESSAGES);
  let budget = Math.max(0, GROQ_MAX_COMBINED_CHARS - latestUserText.length);
  const out: GroqChatMessage[] = [];
  for (let i = trimmed.length - 1; i >= 0; i--) {
    const m = trimmed[i];
    const role: "user" | "assistant" =
      m.role === "assistant" ? "assistant" : "user";
    const c = truncateForGroqPayload(m.content, GROQ_MAX_USER_MESSAGE_CHARS);
    if (c.length <= budget) {
      out.unshift({ role, content: c });
      budget -= c.length;
    } else if (budget > 400) {
      out.unshift({
        role,
        content: c.slice(0, budget) + "\n\n... [earlier context truncated]",
      });
      break;
    } else {
      break;
    }
  }
  return out;
}

/**
 * Streams Groq chat completions as SSE in the same shape the app expects
 * (`event: start` / `token` / `done` with JSON payloads).
 */
export function createGroqAgentSseStream(params: GroqChatParams): ReadableStream<Uint8Array> {
  const encoder = new TextEncoder();
  const keys = params.apiKeys.filter((k) => k.length > 0);
  const chatId = params.conversationId || randomUUID();
  const messages: { role: "system" | "user" | "assistant"; content: string }[] = [];

  if (params.intentHint && params.intentHint.trim()) {
    messages.push({
      role: "system",
      content:
        "## USER-SELECTED MODE (from UI — follow this)\n" +
        params.intentHint.trim(),
    });
  }

  const latest = truncateForGroqPayload(params.messageText, GROQ_MAX_USER_MESSAGE_CHARS);
  const prior = clipHistory(params.conversationHistory, latest);

  for (const m of prior) {
    if (m.role !== "user" && m.role !== "assistant") continue;
    messages.push({
      role: m.role,
      content: m.content,
    });
  }

  messages.push({
    role: "user",
    content: latest,
  });

  return new ReadableStream({
    async start(controller) {
      try {
        if (keys.length === 0) {
          controller.enqueue(
            encoder.encode(
              encodeSse("token", { content: "[Groq] No API keys configured (GROQ_API_KEY)." })
            )
          );
          controller.enqueue(encoder.encode(encodeSse("done", {})));
          controller.close();
          return;
        }

        controller.enqueue(encoder.encode(encodeSse("start", { chat_id: chatId })));

        const body = JSON.stringify({
          model: params.model,
          messages,
          stream: true,
          temperature: 0.7,
        });

        let response: Response | null = null;
        let usedKey = keys[0];
        const retryable = new Set([429, 401, 403]);

        for (const apiKey of keys) {
          usedKey = apiKey;
          const r = await fetch(GROQ_URL, {
            method: "POST",
            headers: {
              Authorization: `Bearer ${apiKey}`,
              "Content-Type": "application/json",
            },
            body,
          });
          if (r.ok) {
            response = r;
            break;
          }
          if (!retryable.has(r.status) || apiKey === keys[keys.length - 1]) {
            const errText = await r.text().catch(() => "");
            controller.enqueue(
              encoder.encode(
                encodeSse("token", {
                  content: `[Groq error ${r.status}] ${errText.slice(0, 500)}`,
                })
              )
            );
            controller.enqueue(encoder.encode(encodeSse("done", {})));
            controller.close();
            return;
          }
        }

        if (!response?.ok) {
          controller.enqueue(
            encoder.encode(
              encodeSse("token", {
                content: "[Groq] All API keys failed (rate limit or auth).",
              })
            )
          );
          controller.enqueue(encoder.encode(encodeSse("done", {})));
          controller.close();
          return;
        }

        if (!response.body) {
          controller.enqueue(encoder.encode(encodeSse("token", { content: "No response body from Groq." })));
          controller.enqueue(encoder.encode(encodeSse("done", {})));
          controller.close();
          return;
        }

        const reader = response.body.getReader();
        const decoder = new TextDecoder();
        let buffer = "";
        let fullAssistantText = "";

        while (true) {
          const { done, value } = await reader.read();
          if (done) break;
          buffer += decoder.decode(value, { stream: true });
          const lines = buffer.split("\n");
          buffer = lines.pop() || "";

          for (const line of lines) {
            const trimmed = line.trim();
            if (!trimmed.startsWith("data:")) continue;
            const json = trimmed.slice(5).trim();
            if (json === "[DONE]") continue;
            try {
              const parsed = JSON.parse(json) as {
                choices?: Array<{ delta?: { content?: string } }>;
              };
              const content = parsed.choices?.[0]?.delta?.content;
              if (content) {
                fullAssistantText += content;
                controller.enqueue(encoder.encode(encodeSse("token", { content })));
              }
            } catch {
              // skip malformed chunks
            }
          }
        }

        const questions = await fetchFollowupQuestions(
          usedKey,
          params.model,
          latest,
          fullAssistantText
        );
        controller.enqueue(encoder.encode(encodeSse("followup", { questions })));
        controller.enqueue(encoder.encode(encodeSse("done", {})));
        controller.close();
      } catch (e) {
        const msg = e instanceof Error ? e.message : "Groq request failed";
        try {
          controller.enqueue(encoder.encode(encodeSse("token", { content: msg })));
          controller.enqueue(encoder.encode(encodeSse("done", {})));
        } finally {
          controller.close();
        }
      }
    },
  });
}
