"use client";
import { useState, useEffect, useRef } from "react";
import { ChatInput } from "@/features/chat/ChatInput";
import { ChatArea, Message } from "@/features/chat/ChatArea";
import { createNewChat, getChatById, saveChat } from "@/lib/chat/chat-storage";
import { getJWTToken, parseChatStream } from "@/lib/api/api-client";
import { getLoginIdSync as getLoginId, getSessionId, createNewSessionId } from "@/lib/api/api-client-helpers";
import { cn } from "@/lib/utils";
import { logClientAudit } from "@/lib/api/audit-client";
import { useElementCssVar } from "@/hooks/use-element-css-var";
import { useTemporaryChat } from "@/context/TemporaryChatContext";

/** Values must match ``SelectItem`` labels and ``api/department_qa_filters.py`` on the helpdesk service. */
function departmentQaForHelpdeskApi(selectedLabel: string | null): string[] {
    const label = (selectedLabel ?? "All Documents").trim();
    if (label === "All Documents") return ["all"];
    return [label];
}

function documentQaForHelpdeskApi(selectedLabel: string | null): string[] {
    const label = (selectedLabel ?? "All Documents").trim();
    if (label === "All Documents") return ["all"];
    return [label.toLowerCase().replace(/\s+/g, "_")];
}
interface HelpdeskChatBotProps {
    chatId?: string;
    onChatChange?: (chatId: string) => void;
    onScrollChange?: (isScrolledDown: boolean) => void;
    isScrolledDown?: boolean;
    isSidebarOpen?: boolean;
}
// async function fetchChatHistory(sessionId: string, limit = 20): Promise<Message[]> {
//     const jwtToken = await getJWTToken();
//     const headers: HeadersInit = {};
//     if (jwtToken) headers["Authorization"] = `Bearer ${jwtToken}`;
//     const response = await fetch(`/api/helpdesk-chatbot/history/${sessionId}?limit=${limit}`, { headers });
//     if (!response.ok) throw new Error("Failed to fetch chat history");
//     const data = await response.json();
//     return (data.messages || []).map(
//         (msg: { role: string; content: string; converse_id: string }, index: number) => ({
//             id: `history-${index}-${msg.role}`,   // ✅ no Date.now() here
//             role: msg.role as "user" | "assistant",
//             content: msg.content,
//             converse_id: msg.converse_id
//         })
//     );
// }
export function HelpdeskChatBot({
    chatId,
    onChatChange,
    onScrollChange,
    isScrolledDown = false,
    isSidebarOpen = true,
}: HelpdeskChatBotProps) {
    const { isTemporaryChatEnabled } = useTemporaryChat();
    const [currentChatId, setCurrentChatId] = useState<string | null>(chatId || null);
    const [messages, setMessages] = useState<Message[]>([]);
    const [isLoading, setIsLoading] = useState(false);
    const [loadResponse, setLoadResponse] = useState(false)
    const [hasMessages, setHasMessage] = useState(false)
    // ✅ Defer sessionId init to client only — avoids SSR/client mismatch
    const [sessionId, setSessionId] = useState<string>("");
    const [selectedFilter, setSelectedFilter] = useState<string | null>(null);
    const [showDropdown, setShowDropdown] = useState(true);
    // ✅ Hydrate sessionId only on the client
    useEffect(() => {
        console.log({ currentChatId, chatId })
        setSessionId(getSessionId());
    }, []);

    useEffect(() => {
        void logClientAudit("page_helpdesk");
    }, []);
    const isLoadingChatRef = useRef(false);
    const prevChatIdRef = useRef<string | undefined>(undefined);
    const isSendingMessageRef = useRef(false);
    // ✅ Stable counter ref for IDs instead of Date.now()
    const msgCounterRef = useRef(0);
    const lastPersistedActivityFingerprintRef = useRef<string | null>(null);
    const composerRef = useRef<HTMLDivElement>(null);
    useElementCssVar(composerRef, "--composer-offset", 140);
    
    // Save chat when messages change (but not during chat loading or streaming)
    useEffect(() => {
      // Don't save if we're currently loading a chat, streaming, or if there are no messages
      // OR if temporary chat mode is enabled
      if (isLoadingChatRef.current || isLoading || messages.length === 0 || isTemporaryChatEnabled) {
        return;
      }

      // Debounce save to prevent rapid updates during streaming
      const saveTimeout = setTimeout(() => {
        // Double-check that we're still not loading/streaming before saving
        // AND that temporary chat mode is still not enabled
        if (isLoading || isTemporaryChatEnabled) {
          return;
        }
    
        const firstUserMessage = messages.find((m) => m.role === "user");
        const lastAssistant = [...messages].reverse().find((m) => m.role === "assistant");
    
        const previewRaw =
          (lastAssistant?.content ? lastAssistant.content : "") ||
          (firstUserMessage?.content ? firstUserMessage.content : "");
        const preview = previewRaw.length > 100 ? `${previewRaw.slice(0, 97)}…` : previewRaw;
    
        const conversationIdToPersist = currentChatId || sessionId || getSessionId();
    
        const chat = {
          id: conversationIdToPersist,
          title: preview || "New Helpdesk Chat",
          preview: preview || "",
          messages,
          timestamp: new Date().toLocaleTimeString("en-US", {
            hour: "numeric",
            minute: "2-digit",
            hour12: true,
          }),
          starred: false,
          sessionId: sessionId || getSessionId(),
        };
    
        const fp = JSON.stringify(messages.map(m => `${m.role}:${m.content.substring(0, 50)}`));
        const bumpActivity = lastPersistedActivityFingerprintRef.current !== fp;
    
        void (async () => {
          try {
            await saveChat(chat, { toolId: 'helpdesk_qa', bumpActivity });
            lastPersistedActivityFingerprintRef.current = fp;
            // Refresh sidebar only after backend has persisted metadata
            window.dispatchEvent(new Event("chatUpdated"));
          } catch (err) {
            console.error("Failed to persist helpdesk conversation:", err);
          }
        })();
      }, 500); // Debounce to 500ms to reduce frequency
    
      return () => clearTimeout(saveTimeout);
    }, [messages, currentChatId, isLoading, sessionId]);
    // Load chat when chatId changes
    useEffect(() => {
        console.log("from useEffect", chatId, isSendingMessageRef.current)
        if (isSendingMessageRef.current) return;
        if (chatId !== prevChatIdRef.current) {
            prevChatIdRef.current = chatId;
            isLoadingChatRef.current = true;
            if (chatId) {
                getChatById(chatId, 'helpdesk_qa')
                    .then((chat) => {
                        if (!isSendingMessageRef.current) {
                            setCurrentChatId(chatId);
                            const msgs = chat?.messages?.length ? chat.messages : [];
                            setMessages(msgs);
                            if (chat?.sessionId) setSessionId(chat.sessionId);
                            if (msgs.length > 0) {
                                setShowDropdown(false);
                                setHasMessage(true)
                            }
                        }
                        isLoadingChatRef.current = false;
                    })
                    .catch(() => {
                        if (!isSendingMessageRef.current) {
                            setCurrentChatId(chatId);
                            setMessages([]);
                        }
                        isLoadingChatRef.current = false;
                    });
            } else {
                if (!isSendingMessageRef.current) {
                    setCurrentChatId(null);
                    setMessages([]);
                }
                isLoadingChatRef.current = false;
            }
        }
    }, [chatId]);

    const handleSendMessage = async (content: string) => {
        isSendingMessageRef.current = true;
        setShowDropdown(false);

        const userMessageId = Date.now().toString()
        // Add user message
        setMessages((prev) => [
            ...prev,
            { id: userMessageId, role: "user", content, converse_id: userMessageId },
        ]);

        // Add assistant message placeholder
        const assistantMessageId = (Date.now() + 1).toString()
        setMessages((prev) => [...prev, { id: assistantMessageId, role: "assistant", content: "", converse_id: assistantMessageId }]);
        setIsLoading(true);
        setHasMessage(true)

        // Streaming LLM response using backend API
        const streamLLMResponse = async () => {
            try {
                const jwtToken = await getJWTToken();
                const headers: HeadersInit = { "Content-Type": "application/json" };
                if (jwtToken) headers["Authorization"] = `Bearer ${jwtToken}`;

                const response = await fetch('/api/chat', {
                    method: 'POST',
                    headers,
                    body: JSON.stringify({
                        messageText: content,
                        conversationId: currentChatId || undefined,
                        context: null,
                        hint: null,
                        loginId: getLoginId(),
                        sessionId: sessionId,
                        files: [],
                        tool_id: 'helpdesk_qa',
                        department_qa: departmentQaForHelpdeskApi(selectedFilter),
                        document_qa: documentQaForHelpdeskApi(selectedFilter),
                        qa_schemas: ['helpdesk_qa', 'document_qa'],
                        isTemporaryChat: isTemporaryChatEnabled,
                    }),
                });

                if (!response.ok) {
                    const errorData = await response.json().catch(() => ({}));
                    throw new Error(errorData.message || "Chat request failed");
                }

                if (!response.body) {
                    throw new Error("No response body");
                }

                const stream = response.body;
                if (!stream) {
                    throw new Error("No response stream");
                }

                // Parse and handle streaming response
                for await (const chunk of parseChatStream(stream)) {
                    if ("agent" in chunk && chunk.agent) {
                        // Agent SSE events
                        if (chunk.eventType === "start" && chunk.data.chat_id) {
                            setCurrentChatId(chunk.data.chat_id as string);
                        }
                        if ((chunk.eventType === "token" || chunk.eventType === "answer") && chunk.data.content) {
                            const content = chunk.data.content as string;
                            setMessages((prev) =>
                                prev.map((msg) =>
                                    msg.id === assistantMessageId
                                        ? { ...msg, content: msg.content + content }
                                        : msg
                                )
                            );
                        }
                        if (chunk.eventType === "followup") {
                            const qs = (chunk.data.questions as string[] | undefined) ?? [];
                            setMessages((prev) =>
                                prev.map((msg) =>
                                    msg.id === assistantMessageId ? { ...msg, followupQuestions: qs } : msg
                                )
                            );
                        }
                        if (chunk.eventType === "done") {
                            setIsLoading(false);
                            isSendingMessageRef.current = false;
                            return;
                        }
                    } else {
                        const legacy = chunk as { content: string; done: boolean; type?: string; chat_id?: string };
                        if (legacy.type === 'start' && legacy.chat_id) {
                            setCurrentChatId(legacy.chat_id);
                        }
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
                            return;
                        }
                    }
                }

                setIsLoading(false);
                setLoadResponse(true)
                isSendingMessageRef.current = false;
            } catch (error) {
                console.error('Streaming error:', error);
                setMessages((prev) =>
                    prev.map((msg) =>
                        msg.id === assistantMessageId
                            ? { ...msg, content: msg.content + '\n\n[We are currently experiencing high traffic. Please try again shortly.]' }
                            : msg
                    )
                );
                setIsLoading(false);
                setLoadResponse(true)
                isSendingMessageRef.current = false;
            } finally {
                setLoadResponse(true)
            }
        };

        streamLLMResponse();
        // setLoadResponse(true)
    };
    const handleRegenerate = async () => {
        const lastUserMessage = [...messages].reverse().find((m) => m.role === "user");
        if (lastUserMessage) {
            setMessages((prev) => prev.slice(0, -1));
            await handleSendMessage(lastUserMessage.content.trim());
        }
    };
    const handleEditMessage = async (messageId: string, newContent: string) => {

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

        // const attachedMatch = newContent.match(/\n\[Attached: (.+?)\]$/);

        // const actualContent = attachedMatch

        //   ? newContent.replace(/\n\[Attached: .+?\]$/, '').trim()

        //   : newContent.trim();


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

            try {

                // Use conversation's sessionId if available, otherwise fall back to global sessionId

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

                const response = await fetch('/api/chat', {

                    method: 'POST',

                    headers,

                    body: JSON.stringify({

                        messageText: newContent,

                        conversationId: currentChatId || undefined,

                        context: null,

                        hint: null,

                        loginId: getLoginId(),

                        sessionId: sessionIdToUse,

                        files: [],

                        tool_id: 'helpdesk_qa',

                        department_qa: departmentQaForHelpdeskApi(selectedFilter),

                        document_qa: documentQaForHelpdeskApi(selectedFilter),

                        qa_schemas: ['helpdesk_qa', 'document_qa'],

                        isTemporaryChat: isTemporaryChatEnabled,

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

                // Parse and handle streaming response

                for await (const chunk of parseChatStream(stream)) {
                    if ("agent" in chunk && chunk.agent) {
                        if (chunk.eventType === "start" && chunk.data.chat_id) {
                            setCurrentChatId(chunk.data.chat_id as string);
                        }
                        if ((chunk.eventType === "token" || chunk.eventType === "answer") && chunk.data.content) {
                            const content = chunk.data.content as string;
                            setMessages((prev) =>
                                prev.map((msg) =>
                                    msg.id === assistantMessageId
                                        ? { ...msg, content: msg.content + content }
                                        : msg
                                )
                            );
                        }
                        if (chunk.eventType === "followup") {
                            const qs = (chunk.data.questions as string[] | undefined) ?? [];
                            setMessages((prev) =>
                                prev.map((msg) =>
                                    msg.id === assistantMessageId ? { ...msg, followupQuestions: qs } : msg
                                )
                            );
                        }
                        if (chunk.eventType === "done") {
                            setIsLoading(false);
                            return;
                        }
                    } else {
                        const legacy = chunk as { content: string; done: boolean; type?: string; chat_id?: string };
                        if (legacy.type === 'start' && legacy.chat_id) {
                            setCurrentChatId(legacy.chat_id);
                        }
                        if (legacy.type === 'content' || legacy.content) {
                            setMessages((prev) =>
                                prev.map((msg) =>
                                    msg.id === assistantMessageId
                                        ? { ...msg, content: msg.content + legacy.content }
                                        : msg
                                )
                            );
                        }
                        if (legacy.type === 'end' || legacy.done) {
                            setIsLoading(false);
                            return;
                        }
                    }
                }
                setIsLoading(false);

            } catch (error) {

                console.error('Streaming error:', error);

                setMessages((prev) =>

                    prev.map((msg) =>

                        msg.id === assistantMessageId

                            ? { ...msg, content: msg.content + '\n\n[We are currently experiencing high traffic. Please try again shortly.]' }

                            : msg

                    )

                );

                setIsLoading(false);

            } finally {
                setLoadResponse(true)
            }

        };

        streamLLMResponse();

    };
    // New Chat reset
    useEffect(() => {
        const handleReset = async () => {
            createNewSessionId();
            const newSessionId = getSessionId();
            // const newChat = await createNewChat();
            // setCurrentChatId(newChat.id);
            setMessages([]);
            setSessionId(newSessionId);
            setIsLoading(false);
            setSelectedFilter(null);
            setShowDropdown(true);
            // onChatChange?.(newChat.id);
        };
        window.addEventListener("newChat", handleReset);
        return () => window.removeEventListener("newChat", handleReset);
    }, [onChatChange]);
    // const hasMessages = messages.length > 0;
    const containerHeight = "h-full min-h-0";
    return (
        <div className={cn("flex flex-col relative transition-all duration-300 overflow-hidden min-h-0", containerHeight)}>
            {hasMessages ? (
                <div className="flex-1 min-h-0">
                    <ChatArea
                        messages={messages}
                        isLoading={isLoading}
                        onRegenerate={handleRegenerate}
                        onEditMessage={handleEditMessage}
                        onScrollChange={onScrollChange}
                        onFollowUpClick={(q) => void handleSendMessage(q)}
                    />
                </div>
            ) : (
                <div className="flex-1 min-h-0" />
            )}

            {/* Always show the ChatInput at the bottom, regardless of whether there are messages */}
            <div
                ref={composerRef}
                className={cn(
                    "fixed bottom-0 left-0 right-0 z-20 bg-background transition-[left] duration-300",
                    isSidebarOpen ? "sm:left-[var(--sidebar-width)]" : "sm:left-0"
                )}
            >
                <div className="px-3 sm:px-6 pb-4 sm:pb-6 pt-0">
                    <ChatInput onSendMessage={handleSendMessage} disabled={isLoading} selectedMode="helpdesk-chatbot" />
                </div>
            </div>
        </div>
    );
}