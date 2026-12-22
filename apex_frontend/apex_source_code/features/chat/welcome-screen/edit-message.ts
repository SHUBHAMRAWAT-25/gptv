/**
 * WelcomeScreen: edit an earlier user message and re-run the chat from there.
 * Moved out of WelcomeScreen.tsx unchanged: the function is the same code; WelcomeScreen
 * builds it on every render, at the same place, with the same values it used before.
 */
import { Message } from "@/features/chat/ChatArea";
import { getSessionId, getLoginIdSync as getLoginId } from "@/lib/api/api-client-helpers";
import { getJWTToken } from "@/lib/api/api-client";
import { normalizeHeavyModesForMessage } from "@/lib/chat/chat-routing";
import { consumeChatStream } from "@/lib/chat/chat-stream-handler";
import { appendChatErrorNotice } from "@/features/chat/welcome-screen/chat-error-notice";

export type HandleEditMessageDeps = {
  messages: import("@/features/chat/ChatArea").Message[];
  setMessages: React.Dispatch<React.SetStateAction<import("@/features/chat/ChatArea").Message[]>>;
  setIsLoading: React.Dispatch<React.SetStateAction<boolean>>;
  threadNavEpochRef: React.MutableRefObject<number>;
  selectedMode: string;
  detailedAnswer: boolean;
  currentChatId: string;
  isSendingMessageRef: React.MutableRefObject<boolean>;
  setCurrentChatId: React.Dispatch<React.SetStateAction<string>>;
};

export function makeHandleEditMessage(deps: HandleEditMessageDeps) {
  const { messages, setMessages, setIsLoading, threadNavEpochRef, selectedMode, detailedAnswer, currentChatId, isSendingMessageRef, setCurrentChatId } = deps;
  return async (messageId: string, newContent: string) => {

    // Find the index of the message being edited

    const messageIndex = messages.findIndex((msg) => msg.id === messageId);

    if (messageIndex === -1) return;

    // Remove all messages after the edited message (including assistant responses)

    const messagesUpToEdit = messages.slice(0, messageIndex);

    // Update the edited message with new content

    const editedMessage: Message = {
      ...messages[messageIndex],
      content: newContent,
    };

    // Set messages to only include up to and including the edited message

    setMessages([...messagesUpToEdit, editedMessage]);

    // Automatically send the edited message to generate a new response

    // Extract the actual content (remove file info if present)

    const attachedMatch = newContent.match(/\n\[Attached: (.+?)\]$/);

    const actualContent = attachedMatch

      ? newContent.replace(/\n\[Attached: .+?\]$/, '').trim()
      : newContent.trim();

    // Extract file names if present

    const fileNames = attachedMatch ? attachedMatch[1].split(", ") : [];

    const storedIdsEdit = editedMessage.attachmentFileIds;

    // Set loading state and create assistant message placeholder

    setIsLoading(true);

    const assistantMessageId = (Date.now() + 1).toString();

    const assistantMessage: Message = {
      id: assistantMessageId,
      role: "assistant",
      content: "",
    };

    setMessages((prev) => [...prev, assistantMessage]);

    // Stream LLM response for the edited message

    const streamLLMResponse = async () => {
      const epochAtStreamStart = threadNavEpochRef.current;

      try {

        const conversationHistoryEdit = messagesUpToEdit
          .filter((m) => m.role === "user" || m.role === "assistant")
          .map((m) => ({ role: m.role as "user" | "assistant", content: m.content }));

        const context =
          storedIdsEdit && storedIdsEdit.length > 0
            ? storedIdsEdit
            : fileNames.length > 0
              ? fileNames
              : undefined;

        const filesForChatEdit =
          storedIdsEdit && storedIdsEdit.length > 0
            ? storedIdsEdit.map((id, i) => ({
                filename: editedMessage.attachmentFileNames?.[i] ?? id,
                content_type: "document",
              }))
            : undefined;

        const sessionIdToUse = getSessionId();

        // Get JWT token for authentication

        const jwtToken = await getJWTToken();

        const headers: HeadersInit = {
          'Content-Type': 'application/json',
        };

        if (jwtToken) {
          headers['Authorization'] = `Bearer ${jwtToken}`;
        }

        //Changing /api/chat/ to /api/chat

        const editMode =
          selectedMode === "presentation"
            ? "ppt"
            : selectedMode === "deep research"
              ? "research"
              : "chat";

        const editRouting = normalizeHeavyModesForMessage(
          actualContent,
          editMode,
          detailedAnswer,
          { hasAttachments: (storedIdsEdit?.length ?? 0) > 0 || fileNames.length > 0 }
        );

        const response = await fetch('/api/chat', {
          method: 'POST',
          headers,
          body: JSON.stringify({
            messageText: editedMessage.content,
            conversationHistory: conversationHistoryEdit,
            conversationId: currentChatId || sessionIdToUse,
            context: context,
            hint: null, // No hint for edited messages
            loginId: getLoginId(),
            sessionId: sessionIdToUse,
            files: filesForChatEdit,
            tool_id: 'chatbot',
            mode: editRouting.mode,
            detailed: editRouting.detailed,
            ppt_options: editedMessage.pptOptions
            ? {
                template: editedMessage.pptOptions.template,
                source_mode: editedMessage.pptOptions.sourceMode,
                force_new: true,
                layout_bias: editedMessage.pptOptions.layoutBias ?? "auto",
                bg_style: editedMessage.pptOptions.bgStyle ?? "auto",
              }
            : undefined,
          }),
        });

        if (!response.ok) {

          const errorData = await response.json();

          throw new Error(errorData.message || 'Chat request failed');

        }

        if (!response.body) {

          throw new Error("No response body");

        }

        const stream = response.body;

        if (!stream) {

          throw new Error("No response stream");

        }

        // Parse and handle streaming response (token, answer, followup, done, …)
        if (await consumeChatStream(stream, assistantMessageId, setMessages, setIsLoading, isSendingMessageRef, setCurrentChatId)) return;

        setIsLoading(false);

      } catch (error) {

        console.error('Streaming error:', error);

        if (epochAtStreamStart !== threadNavEpochRef.current) {
          setIsLoading(false);
          isSendingMessageRef.current = false;
          return;
        }

        setMessages((prev) =>
          prev.map((msg) =>
            msg.id === assistantMessageId
              ? { ...msg, content: appendChatErrorNotice(msg.content, error) }
              : msg
          )
        );

        setIsLoading(false);

        isSendingMessageRef.current = false;

      }

    };

    streamLLMResponse();
    console.log({messages})

  };
}
