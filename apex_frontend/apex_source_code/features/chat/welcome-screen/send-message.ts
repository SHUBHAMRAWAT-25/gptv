/**
 * WelcomeScreen: send a chat message and stream the reply, and regenerate the last reply.
 * Moved out of WelcomeScreen.tsx unchanged: the functions are the same code; WelcomeScreen
 * builds them on every render, at the same place, with the same values it used before.
 */
import { type ResumeAttachmentPayload, getSessionId, getLoginIdSync as getLoginId, fileIdFromUploadPayload } from "@/lib/api/api-client-helpers";
import { PptWizardOptions } from "@/features/presentation/types";
import { prepareLongPasteAsDocument, LONG_PASTE_THRESHOLD_CHARS } from "@/lib/chat/long-paste-as-document";
import { getJWTToken, getContentTypeFromFile } from "@/lib/api/api-client";
import { Message } from "@/features/chat/ChatArea";
import { normalizeHeavyModesForMessage } from "@/lib/chat/chat-routing";
import { consumeChatStream } from "@/lib/chat/chat-stream-handler";
import { appendChatErrorNotice } from "@/features/chat/welcome-screen/chat-error-notice";

export type HandleSendMessageDeps = {
  setSuggestedPromptText: React.Dispatch<React.SetStateAction<string>>;
  toast: ReturnType<typeof import("@/hooks/use-toast").useToast>["toast"];
  isSendingMessageRef: React.MutableRefObject<boolean>;
  currentChatId: string;
  isTemporaryChatEnabled: boolean;
  setCurrentChatId: React.Dispatch<React.SetStateAction<string>>;
  messages: import("@/features/chat/ChatArea").Message[];
  setMessages: React.Dispatch<React.SetStateAction<import("@/features/chat/ChatArea").Message[]>>;
  setIsLoading: React.Dispatch<React.SetStateAction<boolean>>;
  threadNavEpochRef: React.MutableRefObject<number>;
  selectedMode: string;
  detailedAnswer: boolean;
};

export function makeHandleSendMessage(deps: HandleSendMessageDeps) {
  const { setSuggestedPromptText, toast, isSendingMessageRef, currentChatId, isTemporaryChatEnabled, setCurrentChatId, messages, setMessages, setIsLoading, threadNavEpochRef, selectedMode, detailedAnswer } = deps;
  return async (
    content: string,
    files?: File[],
    sessionId?: string,
    hint?: string | null,
    resumeAttachments?: ResumeAttachmentPayload,
    pptOptions?: PptWizardOptions
    ) => {
    // Consume the suggested/sample prompt immediately on send. Otherwise the
    // ChatInput that mounts for the hasMessages view re-populates the input
    // from the stale `suggestedPrompt` prop, and the prompt only disappears
    // when the stream finishes (it used to be cleared in the finally block).
    setSuggestedPromptText("");

    const pastePrep = prepareLongPasteAsDocument(content, files);

    if (pastePrep.blockedByAttachmentLimit) {

      toast({
        title: "Too many attachments",
        description: `Remove one attachment to send more than ${LONG_PASTE_THRESHOLD_CHARS.toLocaleString()} characters as a .txt file.`,
        variant: "destructive",
      });

      return;

    }

    if (pastePrep.spilledToTextFile) {

      toast({
        title: "Long paste attached as .txt",
        description: "The full text was uploaded as a document so it can be parsed reliably.",
      });

    }

    content = pastePrep.content;

    files = pastePrep.files;

    // Set flag to prevent loading effect from interfering

    isSendingMessageRef.current = true;

    // Create new chat if none exists

    // if (!currentChatId) {
    //   const newChat = await createNewChat();
    //   setCurrentChatId(newChat.id);
    //   if (onChatChange) {
    //     onChatChange(newChat.id);
    //   }
    // }

    // Upload files first if any

    // Note: File upload requires conversation_id, so we need to create/use a conversation first

    let uploadedFiles: Array<{ id: string; name: string; url: string; content_type: string; file?: File }> = [];

    if (resumeAttachments?.ids?.length) {
      uploadedFiles = resumeAttachments.ids.map((id, i) => ({
        id,
        name: resumeAttachments.names[i] ?? id,
        url: "",
        content_type: resumeAttachments.contentTypes?.[i] ?? "document",
      }));
    } else if (files && files.length > 0) {

      try {

        // Ensure we have a conversation ID for file upload

        // const convId = currentChatId
        // if (!currentChatId) {
        //   setCurrentChatId(convId);
        //   if (onChatChange) {
        //     onChatChange(convId);
        //   }
        // }

        // Always the current browser session — matches JWT jti for the stream ACL check.
        const sessionIdToUse = getSessionId();
        if (!currentChatId) {
          const chatId = isTemporaryChatEnabled ? `temp_${sessionIdToUse}` : sessionIdToUse;
          setCurrentChatId(chatId);
        }

        const uploadPromises = files.map(async (file) => {

          const formData = new FormData();

          formData.append('file', file);

          formData.append('userId', getLoginId());

          formData.append('sessionId', sessionIdToUse);

          // Get JWT token for authentication

          const jwtToken = await getJWTToken();

          const headers: HeadersInit = {};

          if (jwtToken) {

            headers['Authorization'] = `Bearer ${jwtToken}`;

          }

          const response = await fetch('/api/upload', {
            method: 'POST',
            headers,
            body: formData,
          });

          if (!response.ok) {

            const errorData = await response.json();

            throw new Error(errorData.message || 'Upload failed');

          }

          const result = await response.json();

          return { result: result.data, file };

        });

        const uploadResults = await Promise.all(uploadPromises);

        uploadedFiles = uploadResults.map(({ result, file }) => ({
          id: fileIdFromUploadPayload(result, file.name),
          name: file.name,
          url: (result && typeof result === "object" && "url" in result && typeof (result as { url?: string }).url === "string")
            ? (result as { url: string }).url
            : "",
          content_type: getContentTypeFromFile(file),
          file: file,
        }));

      } catch (error) {

        console.error("Error uploading files:", error);

        // Continue with message even if file upload fails

      }

    }

    /** Prior turns for Groq (no server-side chat memory). */
    // Don't send conversation history when in temporary chat mode
    const conversationHistory = isTemporaryChatEnabled
      ? []
      : messages
          .filter((m) => m.role === "user" || m.role === "assistant")
          .map((m) => ({ role: m.role as "user" | "assistant", content: m.content }));

    const fileInfo = uploadedFiles.length > 0

      ? `\n[Attached: ${uploadedFiles.map(f => f.name).join(", ")}]`
      : "";

    const userTextForApi = content + fileInfo;

    const userMessage: Message = {
      id: Date.now().toString(),
      role: "user",
      content: content + fileInfo,
      ...(uploadedFiles.length > 0 && {
        attachmentFileIds: uploadedFiles.map((f) => f.id),
        attachmentFileNames: uploadedFiles.map((f) => f.name),
      }),
      ...(pptOptions && { pptOptions }),
    };

    setMessages((prev) => [...prev, userMessage]);

    setIsLoading(true);

    // Create assistant message for streaming

    const assistantMessageId = (Date.now() + 1).toString();

    const assistantMessage: Message = {
      id: assistantMessageId,
      role: "assistant",
      content: "",
    };

    setMessages((prev) => [...prev, assistantMessage]);

    // Streaming LLM response using backend API

    const streamLLMResponse = async () => {
      const epochAtStreamStart = threadNavEpochRef.current;

      try {

        // Backend /chat/message expects file ids (not names) in `files` — see app/api/chat/route.ts

        const context = uploadedFiles.length > 0

          ? uploadedFiles.map((f) => f.id)
          : undefined;

        // Prepare file information for chat API (only if files are attached)

        const filesForChat = uploadedFiles.length > 0

          ? uploadedFiles.map(f => ({
              filename: f.name,
              content_type: f.content_type,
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

        const chatMode =
          selectedMode === "presentation"
            ? "ppt"
            : selectedMode === "deep research"
              ? "research"
              : "chat";

        const routing = normalizeHeavyModesForMessage(
          content,
          chatMode,
          detailedAnswer,
          { hasAttachments: uploadedFiles.length > 0 }
        );

        const response = await fetch('/api/chat', {
          method: 'POST',
          headers,
          body: JSON.stringify({
            messageText: userTextForApi,
            conversationHistory,
            conversationId: currentChatId || sessionIdToUse,
            context: context,
            hint: hint || null,
            loginId: getLoginId(),
            sessionId: sessionIdToUse,
            files: filesForChat,
            tool_id: 'chatbot',
            mode: routing.mode,
            detailed: routing.detailed,
            isTemporaryChat: isTemporaryChatEnabled, // Pass temporary chat flag to backend
            ppt_options: pptOptions
              ? {
                  template: pptOptions.template,
                  source_mode: pptOptions.sourceMode,
                  force_new: true,
                  layout_bias: pptOptions.layoutBias ?? "auto",
                  bg_style: pptOptions.bgStyle ?? "auto",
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

        // Parse and handle streaming response (token, answer, followup, thinking, done, …)
        try {
          if (await consumeChatStream(stream, assistantMessageId, setMessages, setIsLoading, isSendingMessageRef, setCurrentChatId)) return;
        } finally {
          setIsLoading(false);
          isSendingMessageRef.current = false;
        }

      } catch (error) {

        // "Busy" (too many requests in progress) is an expected, user-facing state:
        // log it as a warning so the dev error overlay does not pop up for it.
        const errText = error instanceof Error ? error.message : String(error);
        if (/request\(s\) in progress|heavy load/i.test(errText)) {
          console.warn('[APEX chat] Server busy:', errText);
        } else {
          console.error('[APEX chat] Streaming error:', error);
        }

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

        // Reset flag even on error

        isSendingMessageRef.current = false;

      }

    };

    streamLLMResponse();

  };
}

export type HandleRegenerateDeps = {
  messages: import("@/features/chat/ChatArea").Message[];
  setMessages: React.Dispatch<React.SetStateAction<import("@/features/chat/ChatArea").Message[]>>;
  handleSendMessage: (content: string, files?: File[], sessionId?: string, hint?: string, resumeAttachments?: import("@/lib/api/api-client-helpers").ResumeAttachmentPayload, pptOptions?: import("@/features/presentation/types").PptWizardOptions) => Promise<void>;
  conversationSessionId: string;
};

export function makeHandleRegenerate(deps: HandleRegenerateDeps) {
  const { messages, setMessages, handleSendMessage, conversationSessionId } = deps;
  return async () => {

    if (messages.length >= 2) {

      const lastUserMessage = [...messages].reverse().find(m => m.role === "user");

      if (lastUserMessage) {

        // Remove the last assistant message

        setMessages((prev) => prev.slice(0, -1));

        // Extract content without file info

        const content = lastUserMessage.content.replace(/\n\[Attached: .+?\]$/, '').trim();

        const resume: ResumeAttachmentPayload | undefined =
          lastUserMessage.attachmentFileIds && lastUserMessage.attachmentFileIds.length > 0
            ? {
                ids: lastUserMessage.attachmentFileIds,
                names: lastUserMessage.attachmentFileNames ?? lastUserMessage.attachmentFileIds,
              }
            : undefined;

        await handleSendMessage(content, undefined, conversationSessionId, null, resume);

      }

    }

  };
}
