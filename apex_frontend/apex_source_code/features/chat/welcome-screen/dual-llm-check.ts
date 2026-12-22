/**
 * WelcomeScreen: send a message to two models side by side (dual LLM check).
 * Moved out of WelcomeScreen.tsx unchanged: the function is the same code; WelcomeScreen
 * builds it on every render, at the same place, with the same values it used before.
 */
import { getJWTToken } from "@/lib/api/api-client";
import { getSessionId, getLoginIdSync as getLoginId } from "@/lib/api/api-client-helpers";
import { normalizeHeavyModesForMessage } from "@/lib/chat/chat-routing";
import { consumeChatStream } from "@/lib/chat/chat-stream-handler";
import { appendChatErrorNotice } from "@/features/chat/welcome-screen/chat-error-notice";

export type HandleCheckDeps = {
  setSuggestedPromptText: React.Dispatch<React.SetStateAction<string>>;
  commitDualLLMSelection: (selectedOverride?: "response1" | "response2") => void;
  setDualLLMResponses: React.Dispatch<React.SetStateAction<{ response1: { content: string; model: string; messageId: string; }; response2: { content: string; model: string; messageId: string; }; selected: "response1" | "response2"; }>>;
  setDualLLMMessage: React.Dispatch<React.SetStateAction<string>>;
  setMessages: React.Dispatch<React.SetStateAction<import("@/features/chat/ChatArea").Message[]>>;
  isTemporaryChatEnabled: boolean;
  setIsLoading: React.Dispatch<React.SetStateAction<boolean>>;
  messages: import("@/features/chat/ChatArea").Message[];
  selectedMode: string;
  detailedAnswer: boolean;
  currentChatId: string;
  isSendingMessageRef: React.MutableRefObject<boolean>;
  setCurrentChatId: React.Dispatch<React.SetStateAction<string>>;
};

export function makeHandleCheck(deps: HandleCheckDeps) {
  const { setSuggestedPromptText, commitDualLLMSelection, setDualLLMResponses, setDualLLMMessage, setMessages, isTemporaryChatEnabled, setIsLoading, messages, selectedMode, detailedAnswer, currentChatId, isSendingMessageRef, setCurrentChatId } = deps;
  return async (message: string) => {
    if (!message.trim()) return;

    // Clear the suggested prompt so the remounted ChatInput (hasMessages view)
    // does not re-populate the input from the stale sample prompt.
    setSuggestedPromptText("");

    // Commit any pending dual LLM selection from the previous turn before
    // starting a new one (drops the unselected placeholder from history).
    commitDualLLMSelection();

    // Clear previous dual LLM responses
    setDualLLMResponses(null);
    setDualLLMMessage(message);

    const userMessageId = Date.now().toString();
    const response1Id = (Date.now() + 1).toString();
    const response2Id = (Date.now() + 2).toString();

    // Show the user's request in the thread; each email turn uses only this instruction
    // (not prior assistant drafts from older dual-LLM picks — those skew the model).
    setMessages((prev) => [
      ...prev,
      {
        id: userMessageId,
        role: "user",
        content: message,
      },
      {
        id: response1Id,
        role: "assistant",
        content: "",
      },
      {
        id: response2Id,
        role: "assistant",
        content: "",
      },
    ]);

    // Initialize dual LLM responses with empty content but don't show selection buttons yet
    // We'll update this after both responses are generated
    setDualLLMResponses({
      response1: { content: "", model: "apex-coder-max", messageId: response1Id },
      response2: { content: "", model: "apex-coder-core", messageId: response2Id },
      selected: null // Don't pre-select any response until they're generated
    });

    // Add temporary chat flag to both requests
    const tempChatPayload = { isTemporaryChat: isTemporaryChatEnabled };

    setIsLoading(true);

    try {
      // Get JWT token for authentication
      const jwtToken = await getJWTToken();
      const headers: HeadersInit = {
        'Content-Type': 'application/json',
      };
      if (jwtToken) {
        headers['Authorization'] = `Bearer ${jwtToken}`;
      }

      const sessionIdToUse = getSessionId();
      const emailHint = "CONTROL_KEY-dialog_002|tone-Formal";
      const conversationHistory = [{ role: "user" as const, content: message }];
      const userTextForApi = message;

      // Prepare file information for chat API
      const uploadedFiles = messages.filter(m => m.role === "user" && m.attachmentFileIds)
        .slice(-1) // Get last message with attachments
        .flatMap(m => m.attachmentFileIds || [])
        .map((id, i) => ({
          id,
          name: uploadedFiles[i]?.name ?? id,
          url: "",
          content_type: "document",
        }));

      const filesForChat = uploadedFiles.length > 0
        ? uploadedFiles.map(f => ({
            filename: f.name,
            content_type: f.content_type,
          }))
        : undefined;

      const context = uploadedFiles.length > 0
        ? uploadedFiles.map((f) => f.id)
        : undefined;

      const chatMode =
        selectedMode === "presentation"
          ? "ppt"
          : selectedMode === "deep research"
            ? "research"
            : "chat";

      const routing = normalizeHeavyModesForMessage(
        message,
        chatMode,
        detailedAnswer,
        { hasAttachments: uploadedFiles.length > 0 }
      );

      // Make concurrent requests to both LLMs
      const [response1, response2] = await Promise.all([
        fetch('/api/chat', {
          method: 'POST',
          headers,
          body: JSON.stringify({
            messageText: userTextForApi,
            conversationHistory,
            conversationId: currentChatId || sessionIdToUse,
            context: context,
            hint: emailHint,
            loginId: getLoginId(),
            sessionId: sessionIdToUse,
            files: filesForChat,
            tool_id: 'chatbot',
            mode: routing.mode,
            detailed: routing.detailed,
            isTemporaryChat: isTemporaryChatEnabled, // Pass temporary chat flag to backend
          }),
        }),
        fetch('/api/chat', {
          method: 'POST',
          headers,
          body: JSON.stringify({
            messageText: userTextForApi,
            conversationHistory,
            conversationId: currentChatId || sessionIdToUse,
            context: context,
            hint: emailHint,
            loginId: getLoginId(),
            sessionId: sessionIdToUse,
            files: filesForChat,
            tool_id: 'chatbot',
            mode: routing.mode,
            detailed: routing.detailed,
            isTemporaryChat: isTemporaryChatEnabled, // Pass temporary chat flag to backend
          }),
        })
      ]);

      if (!response1.ok || !response2.ok) {
        const errorData1 = await response1.json().catch(() => ({}));
        const errorData2 = await response2.json().catch(() => ({}));
        throw new Error(errorData1.message || errorData2.message || 'Chat request failed');
      }

      if (!response1.body || !response2.body) {
        throw new Error("No response body");
      }

      // Parse and handle streaming responses
      const streamResponse1 = async () => {
        const stream = response1.body;
        if (!stream) return;

        try {
          if (await consumeChatStream(stream, response1Id, setMessages, setIsLoading, isSendingMessageRef, setCurrentChatId)) return;
        } finally {
          // Don't set isLoading to false here - we'll do it after both streams complete
        }
      };

      const streamResponse2 = async () => {
        const stream = response2.body;
        if (!stream) return;

        try {
          if (await consumeChatStream(stream, response2Id, setMessages, setIsLoading, isSendingMessageRef, setCurrentChatId)) return;
        } finally {
          // Loading state cleared after both streams complete (see below).
        }
      };

      await Promise.all([streamResponse1(), streamResponse2()]);
      setIsLoading(false);
      isSendingMessageRef.current = false;

      // Update dual LLM responses with the final content from messages
      const response1Content = messages.find(m => m.id === response1Id)?.content || "";
      const response2Content = messages.find(m => m.id === response2Id)?.content || "";

      // No pre-selection — the user must explicitly pick a response.
      setDualLLMResponses({
        response1: { content: response1Content, model: "apex-coder-max", messageId: response1Id },
        response2: { content: response2Content, model: "apex-coder-core", messageId: response2Id },
        selected: null
      });

    } catch (error) {
      console.error('[APEX dual LLM] Streaming error:', error);
      setIsLoading(false);
      isSendingMessageRef.current = false;
      // Add error message to both responses (plain text, not markdown)
      setMessages((prev) =>
        prev.map((msg) =>
          msg.id === response1Id || msg.id === response2Id
            ? { ...msg, content: appendChatErrorNotice(msg.content, error) }
            : msg
        )
      );
    }
  };
}
