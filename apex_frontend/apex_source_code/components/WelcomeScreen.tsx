"use client";

import { useState, useEffect, useRef, useCallback } from "react";
import { MCPConnectorModal } from "@/components/MCPConnectorModal";

import React from "react";

import "@/components/WelcomeScreen.css";

import { useTheme } from "next-themes";

import { ChatInput } from "@/components/ChatInput";

import { ChatArea, Message } from "@/components/ChatArea";

import { ChatSession, createNewChat, saveChat, getChatById } from "@/lib/chat-storage";

import {
  heuristicSidebarTitle,
  fetchSuggestedChatTitle,
  isWeakSidebarTitle,
  stripAttachments,
} from "@/lib/chat-title";

import { messageThreadFingerprint } from "@/lib/message-fingerprint";

import { parseChatStream, getContentTypeFromFile, getJWTToken } from "@/lib/api-client";

import { applyChatStreamChunk } from "@/lib/chat-stream-handler";
import { formatErrorForUser } from "@/lib/error-handler";

import { normalizeHeavyModesForMessage } from "@/lib/chat-routing";

function appendChatErrorNotice(content: string, error: unknown): string {
  const notice = formatErrorForUser(error);
  return content.trim() ? `${content}\n\n${notice}` : notice;
}

import {
  getLoginIdSync as getLoginId,
  getSessionId,
  createNewSessionId,
  fileIdFromUploadPayload,
  type ResumeAttachmentPayload,
} from "@/lib/api-client-helpers";

import { Button } from "@/components/ui/button";

import { Mail, Image, FileText, X, Code, ClipboardList, ChevronLeft, ChevronRight, Presentation, LayoutGrid, BookOpen, Pencil, AlertTriangle, ClipboardCheck, RefreshCw, GraduationCap, Headphones, Check, Moon, Eye, EyeOff, Lock } from "lucide-react";

import { useTemporaryChat } from "@/context/TemporaryChatContext";

import { cn } from "@/lib/utils";

import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from "@/components/ui/tooltip";

import { useToast } from "@/hooks/use-toast";

import { useElementCssVar } from "@/hooks/use-element-css-var";

import { PptWizardOptions } from "@/components/PresentationWizard/types";
import type { PptLayoutBias } from "@/lib/ppt-design-options";
import { ThemePicker } from "@/components/PresentationWizard/ThemePicker";
import { usePptTemplates } from "@/hooks/use-ppt-templates";
import { FALLBACK_TEMPLATES } from "@/lib/ppt-templates";
import { getLastUsedTemplate, setLastUsedTemplate } from "@/lib/ppt-wizard-storage";

import {
  LONG_PASTE_THRESHOLD_CHARS,
  prepareLongPasteAsDocument,
} from "@/lib/long-paste-as-document";

import { getConfig } from "@/lib/config";

import { getTimeBasedGreeting } from "@/lib/time-based-greeting";

interface WelcomeScreenProps {

  chatId?: string;

  /** Bumps when the user picks another thread or starts a new chat; invalidates in-flight stream handlers. */
  threadNavEpoch?: number;

  onChatChange?: (chatId: string) => void;

  onScrollChange?: (isScrolledDown: boolean) => void;

  isScrolledDown?: boolean;

  isSidebarOpen?: boolean;

}

export function WelcomeScreen({ chatId, threadNavEpoch = 0, onChatChange, onScrollChange, isScrolledDown = false, isSidebarOpen = true }: WelcomeScreenProps) {

  const { theme } = useTheme();

  const { toast } = useToast();

  const [mounted, setMounted] = useState(false);

  const { isTemporaryChatEnabled } = useTemporaryChat();

  const [currentChatId, setCurrentChatId] = useState<string | null>(chatId || null);

  const [messages, setMessages] = useState<Message[]>([]);

  const pptWizardEnabled = getConfig().assistantModes.presentation?.wizardEnabled !== false;
  const hasActiveDeck = messages.some((m) =>
    m.artifacts?.some((a) => a.type === "ppt")
  );

  const [isLoading, setIsLoading] = useState(false);

  const [conversationSessionId, setConversationSessionId] = useState<string | null>(null); // Store sessionId from loaded conversation

  const [selectedMode, setSelectedMode] = useState<string | null>(null); // Track selected assistant mode
  const [suggestedPrompt, setSuggestedPromptText] = useState<string>("");
  // Wrap setter so clicking the same prompt twice always re-triggers ChatInput's effect
  const setSuggestedPrompt = useCallback((text: string) => {
    setSuggestedPromptText("");
    // Empty-string update runs synchronously in the batch; set the real value after
    setTimeout(() => setSuggestedPromptText(text), 0);
  }, []);
  const [chatTitle, setChatTitle] = useState<string | undefined>(undefined);
  // Presentation theme, picked next to the Presentation bubble. "auto" = let APEX decide.
  const { data: pptTemplates = FALLBACK_TEMPLATES } = usePptTemplates(selectedMode === "presentation");
  const [pptThemeId, setPptThemeId] = useState("auto");
  const [pptLayoutBias, setPptLayoutBias] = useState<PptLayoutBias>("auto");
  // Falls back to "auto" when the remembered theme is no longer offered.
  const pptTheme = pptTemplates.find((t) => t.id === pptThemeId);
  // Theme of the open deck, read from the "Template:" / "Theme:" line of its latest reply.
  const deckReply = messages.findLast((m) => m.artifacts?.some((a) => a.type === "ppt"));
  const deckThemeLabel = deckReply?.content.match(/\b(?:Template|Theme):\s*`?(NSE \w+)/)?.[1];
  const deckTheme = pptTemplates.find((t) => t.label === deckThemeLabel);

  useEffect(() => {
    const lastUsed = getLastUsedTemplate();
    if (lastUsed) queueMicrotask(() => setPptThemeId(lastUsed));
  }, []);

  const handlePptThemeChange = (id: string) => {
    setPptThemeId(id);
    setLastUsedTemplate(id);
  };

  const [detailedAnswer, setDetailedAnswer] = useState(false);

  // Incognito mode state - when enabled, chats won't be saved to Redis
  const [isIncognitoMode, setIsIncognitoMode] = useState(false);

  const isLoadingChatRef = useRef(false);

  /** Must start `undefined`, not `chatId`, so remount (e.g. Strict Mode) still loads history when `chatId` is set. */
  const prevChatIdRef = useRef<string | undefined>(undefined);

  const isSendingMessageRef = useRef(false);

  const threadNavEpochRef = useRef(threadNavEpoch);

  threadNavEpochRef.current = threadNavEpoch;

  /** Latest `chatId` from props — used to drop stale getChatById results after faster thread switches. */
  const selectedChatIdRef = useRef<string | undefined>(undefined);

  selectedChatIdRef.current = chatId;

  /** Matches last successful save / load — if save sees same fingerprint, we do not bump Redis "recent" time. */
  const lastPersistedActivityFingerprintRef = useRef<string | null>(null);

  /**
   * Latest debounced auto-save, flushed synchronously when navigating away (chatId change)
   * so a just-finished chat is never lost to the 500ms debounce window (clearTimeout on
   * effect cleanup otherwise silently discards it — see the auto-save effect below).
   */
  const pendingSaveRef = useRef<{ timeoutId: ReturnType<typeof setTimeout>; flush: () => void } | null>(null);

  /** Sidebar title last seen from list/load (Redis); used so we do not overwrite a good name with heuristics. */
  const persistedTitleFromListRef = useRef<string | null>(null);

  /** Preserved across debounced autosaves so starring is not cleared on every message. */
  const chatStarredRef = useRef(false);

  /** One LLM title suggestion per conversation id (skip if Redis already has a strong title). */
  const llmSidebarTitleDoneForChatIdRef = useRef<Set<string>>(new Set());

  const bubbleScrollContainerRef = useRef<HTMLDivElement>(null);

  const composerRef = useRef<HTMLDivElement>(null);

  useElementCssVar(composerRef, "--composer-offset", 8);

  const [canScrollLeft, setCanScrollLeft] = useState(false);

  const [canScrollRight, setCanScrollRight] = useState(false);

  const [isBubbleOpen, setIsBubbleOpen] = useState(false);
  const [displayName, setDisplayName] = useState("there");
  const [isMCPConnectorOpen, setIsMCPConnectorOpen] = useState(false);
  // Image generation is always shown and opens IMAGE_GEN_REDIRECT_URL (backend llm.env / .env) in a new tab.
  const imageGenUrlRef = useRef<string | null>(null);
  // True once the backend has answered, so "no link set" is known rather than "not loaded yet".
  const imageGenCheckedRef = useRef(false);
  const loadImageGenUrl = useCallback(async (): Promise<string | null> => {
    try {
      const token = await getJWTToken().catch(() => null);
      const res = await fetch("/api/image-generation/status", {
        headers: token ? { Authorization: `Bearer ${token}` } : {},
        cache: "no-store",
      });
      if (!res.ok) return imageGenUrlRef.current;
      const data = (await res.json()) as { redirect_url?: unknown };
      const url = typeof data.redirect_url === "string" ? data.redirect_url : "";
      imageGenUrlRef.current = /^https?:\/\//i.test(url) ? url : null;
      imageGenCheckedRef.current = true;
    } catch {
      /* not loaded: retried on click */
    }
    return imageGenUrlRef.current;
  }, []);
  useEffect(() => {
    void loadImageGenUrl();
    // A link added to the env file later is picked up when the user returns to the tab.
    const onFocus = () => void loadImageGenUrl();
    window.addEventListener("focus", onFocus);
    return () => window.removeEventListener("focus", onFocus);
  }, [loadImageGenUrl]);
  const notifyNoImageGenLink = () => {
    toast(
      imageGenCheckedRef.current
        ? {
            title: "Image generation link is not set",
            description: "Add IMAGE_GEN_REDIRECT_URL in the backend llm.env file.",
          }
        : {
            title: "Image generation is not available",
            description: "Could not reach the backend. Please try again.",
          },
    );
  };
  const openImageGeneration = () => {
    const url = imageGenUrlRef.current;
    if (url) {
      window.open(url, "_blank", "noopener,noreferrer");
      return;
    }
    if (imageGenCheckedRef.current) {
      notifyNoImageGenLink();
      return;
    }
    // Link not known yet: open the tab inside the click (pop-up blockers allow it),
    // then point it at the link, or close it if no link is configured.
    const tab = window.open("about:blank", "_blank");
    void loadImageGenUrl().then((link) => {
      if (link && tab) {
        tab.opener = null;
        tab.location.href = link;
      } else {
        tab?.close();
        if (!link) notifyNoImageGenLink();
      }
    });
  };

  // Dual LLM state
  const [dualLLMResponses, setDualLLMResponses] = useState<{
    response1: { content: string; model: string; messageId: string } | null;
    response2: { content: string; model: string; messageId: string } | null;
    selected: "response1" | "response2" | null;
  } | null>(null);

  const [dualLLMMessage, setDualLLMMessage] = useState<string | null>(null);

  // Refs to track response content during streaming
  const response1ContentRef = useRef("");
  const response2ContentRef = useRef("");

  useEffect(() => {

    setMounted(true);

  }, []);

  useEffect(() => {

    fetch('/api/user')

      .then(r => r.json())

      .then(data => {

        const id = data?.loginId || data?.data?.loginId;

        if (id && id.toLowerCase() !== 'other') {

          const name = (id as string)

            .split(/[_.\-]+/)

            .map((p: string) => p.charAt(0).toUpperCase() + p.slice(1))

            .join(' ');

          setDisplayName(name);

        }

      })

      .catch(() => {});

  }, []);

  // Clear assistant bubbles / "research" when the user starts a new chat or picks another
  // thread in the sidebar (threadNavEpoch bumps). Do NOT tie this to `chatId` — when the
  // first message assigns a new chat id, epoch is unchanged, so the active bubble stays.
  const prevThreadNavEpochRef = useRef<number | null>(null);
  useEffect(() => {
    if (prevThreadNavEpochRef.current === null) {
      prevThreadNavEpochRef.current = threadNavEpoch;
      return;
    }
    if (prevThreadNavEpochRef.current === threadNavEpoch) {
      return;
    }
    prevThreadNavEpochRef.current = threadNavEpoch;
    setSelectedMode(null);
    setDetailedAnswer(false);
    setIsBubbleOpen(false);
  }, [threadNavEpoch]);

  /**
   * Commit a pending dual LLM selection: drop the unselected placeholder from
   * `messages` so only the chosen response stays in the chat history.
   * If nothing was selected, both responses are kept.
   * `selectedOverride` lets callers pass the just-chosen selection directly
   * (avoids reading a stale `dualLLMResponses` closure right after a setState).
   */
  const commitDualLLMSelection = (selectedOverride?: "response1" | "response2" | null) => {
    if (!dualLLMResponses) return;
    const selected = selectedOverride !== undefined ? selectedOverride : dualLLMResponses.selected;
    const r1Id = dualLLMResponses.response1?.messageId;
    const r2Id = dualLLMResponses.response2?.messageId;
    if (selected === "response1" && r2Id) {
      setMessages((prev) => prev.filter((m) => m.id !== r2Id));
    } else if (selected === "response2" && r1Id) {
      setMessages((prev) => prev.filter((m) => m.id !== r1Id));
    }
  };

  // Handle Check button click for dual LLM
  const handleCheck = async (message: string) => {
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
          for await (const chunk of parseChatStream(stream)) {
            if ("agent" in chunk && chunk.agent) {
              const ev = chunk as { agent: true; eventType: string; data: Record<string, unknown> };
              if (ev.eventType === "start" && ev.data.chat_id) {
                setCurrentChatId(ev.data.chat_id as string);
              }
            } else {
              const legacy = chunk as { type?: string; chat_id?: string; done?: boolean };
              if (legacy.type === "start" && legacy.chat_id) {
                setCurrentChatId(legacy.chat_id);
              }
            }
            const ended = applyChatStreamChunk(
              chunk,
              response1Id,
              setMessages,
              setIsLoading,
              isSendingMessageRef
            );
            if (ended) return;
          }
        } finally {
          // Don't set isLoading to false here - we'll do it after both streams complete
        }
      };

      const streamResponse2 = async () => {
        const stream = response2.body;
        if (!stream) return;

        try {
          for await (const chunk of parseChatStream(stream)) {
            if ("agent" in chunk && chunk.agent) {
              const ev = chunk as { agent: true; eventType: string; data: Record<string, unknown> };
              if (ev.eventType === "start" && ev.data.chat_id) {
                setCurrentChatId(ev.data.chat_id as string);
              }
            } else {
              const legacy = chunk as { type?: string; chat_id?: string; done?: boolean };
              if (legacy.type === "start" && legacy.chat_id) {
                setCurrentChatId(legacy.chat_id);
              }
            }
            const ended = applyChatStreamChunk(
              chunk,
              response2Id,
              setMessages,
              setIsLoading,
              isSendingMessageRef
            );
            if (ended) return;
          }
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

  // Load chat when chatId changes

  useEffect(() => {

    // Only load if chatId actually changed

    if (chatId !== prevChatIdRef.current) {

      // Navigating away from the previous chat: flush its pending debounced save immediately
      // instead of letting the effect cleanup below silently clearTimeout() it away.
      if (pendingSaveRef.current) {
        clearTimeout(pendingSaveRef.current.timeoutId);
        const flush = pendingSaveRef.current.flush;
        pendingSaveRef.current = null;
        flush();
      }

      prevChatIdRef.current = chatId;

      isLoadingChatRef.current = true;

      isSendingMessageRef.current = false;

      if (chatId) {

        const requestedId = chatId;

        persistedTitleFromListRef.current = null;

        getChatById(requestedId, "chatbot")
          .then((chat) => {
            if (selectedChatIdRef.current !== requestedId) {
              isLoadingChatRef.current = false;
              return;
            }

            console.log("from welocm ", chat);

            persistedTitleFromListRef.current = chat?.title ?? null;
            chatStarredRef.current = Boolean(chat?.starred);

            if (chat && requestedId && !isWeakSidebarTitle(chat?.title ?? "")) {
              llmSidebarTitleDoneForChatIdRef.current.add(requestedId);
            }

            // Outgoing messages must use the current browser session id so the JWT jti
            // matches the stream ACL on the backend (see routes_chat._jwt_allows_chat_stream_read).
            // Backend load_conversation_get already restores history into (loginId, getSessionId()),
            // so the agent still sees the loaded thread even though we drop the stored session.
            const browserSessionId = getSessionId();

            if (chat && chat.messages && chat.messages.length > 0) {
              setCurrentChatId(requestedId);

              setMessages(chat.messages);

              setConversationSessionId(browserSessionId);

              lastPersistedActivityFingerprintRef.current = messageThreadFingerprint(chat.messages);
            } else {
              setCurrentChatId(requestedId);

              setMessages((prev) => {
                const next = prev.length > 0 ? prev : [];
                lastPersistedActivityFingerprintRef.current = messageThreadFingerprint(next);
                return next;
              });

              setConversationSessionId(browserSessionId);
            }

            isLoadingChatRef.current = false;
          })
          .catch((error) => {
            console.error("Error loading chat:", error);

            if (selectedChatIdRef.current !== requestedId) {
              isLoadingChatRef.current = false;
              return;
            }

            setCurrentChatId(requestedId);

            setMessages((prev) => (prev.length > 0 ? prev : []));

            setConversationSessionId(null);

            isLoadingChatRef.current = false;
          });

      } else {

        // Reset when chatId is cleared

        if (!isSendingMessageRef.current) {

          setCurrentChatId(null);

          setMessages([]);

          setConversationSessionId(null);

          lastPersistedActivityFingerprintRef.current = null;

          persistedTitleFromListRef.current = null;
          chatStarredRef.current = false;

        }

        isLoadingChatRef.current = false;

      }

    }

  }, [chatId]);

  useEffect(() => {
    const onStarred = (ev: Event) => {
      const detail = (ev as CustomEvent<{ chatId?: string; starred?: boolean }>).detail;
      const activeId = currentChatId || chatId;
      if (!detail?.chatId || !activeId || detail.chatId !== activeId) return;
      if (typeof detail.starred === "boolean") {
        chatStarredRef.current = detail.starred;
      }
    };
    window.addEventListener("apexChatStarred", onStarred);
    return () => window.removeEventListener("apexChatStarred", onStarred);
  }, [chatId, currentChatId]);

  // Save chat when messages change (but not during chat loading or streaming)

  useEffect(() => {

    // Don't save if we're currently loading a chat, streaming, or if there are no messages
    // OR if temporary chat mode is enabled

    if (isLoadingChatRef.current || isLoading || messages.length === 0 || isTemporaryChatEnabled) {

      return;

    }

    // Debounce save to prevent rapid updates during streaming

    const runSave = () => {

      pendingSaveRef.current = null;

      // Double-check that we're still not loading/streaming before saving
      // AND that temporary chat mode is still not enabled

      if (isLoading || isTemporaryChatEnabled) {

        return;

      }

      const firstUserMessage = messages.find((m) => m.role === "user");

      const lastAssistant = [...messages].reverse().find((m) => m.role === "assistant");

      const previewRaw =
        (lastAssistant?.content ? stripAttachments(lastAssistant.content) : "") ||
        (firstUserMessage?.content ? stripAttachments(firstUserMessage.content) : "");

      const preview = previewRaw.length > 100 ? `${previewRaw.slice(0, 97)}…` : previewRaw;

      const conversationIdToPersist = currentChatId || conversationSessionId || getSessionId();

      let title = heuristicSidebarTitle(messages);

      if (persistedTitleFromListRef.current && !isWeakSidebarTitle(persistedTitleFromListRef.current)) {

        title = persistedTitleFromListRef.current;

      }

      setChatTitle(title || undefined);

      const hasUserAssistantPair =

        messages.some((m) => m.role === "assistant" && stripAttachments(m.content || "").length > 0) &&
        messages.some((m) => m.role === "user");

      const chat: ChatSession = {

        id: conversationIdToPersist,

        title: title || "New Chat",

        preview: preview || "",

        messages,

        timestamp: new Date().toLocaleTimeString("en-US", {
          hour: "numeric",
          minute: "2-digit",
          hour12: true,
        }),

        starred: chatStarredRef.current,

        sessionId: conversationSessionId || getSessionId(),

      };

      const fp = messageThreadFingerprint(messages);

      const bumpActivity = lastPersistedActivityFingerprintRef.current !== fp;

      void (async () => {
        try {

          let finalTitle = chat.title;

          if (
            !llmSidebarTitleDoneForChatIdRef.current.has(conversationIdToPersist) &&
            hasUserAssistantPair
          ) {

            const suggested = await fetchSuggestedChatTitle(messages);

            if (suggested) {

              finalTitle = suggested;

              persistedTitleFromListRef.current = suggested;

            }

            llmSidebarTitleDoneForChatIdRef.current.add(conversationIdToPersist);

          }

          await saveChat({ ...chat, title: finalTitle }, { bumpActivity, toolId: 'chatbot' });

          lastPersistedActivityFingerprintRef.current = fp;

          // Refresh sidebar only after backend has persisted metadata (avoids stale list / duplicate times)

          window.dispatchEvent(new Event("chatUpdated"));

        } catch (err) {

          console.error("Failed to persist conversation to Redis:", err);

        }

      })();

    };

    const saveTimeout = setTimeout(runSave, 500); // Increased debounce to 500ms to reduce frequency

    pendingSaveRef.current = { timeoutId: saveTimeout, flush: runSave };

    return () => {
      clearTimeout(saveTimeout);
      if (pendingSaveRef.current?.timeoutId === saveTimeout) {
        pendingSaveRef.current = null;
      }
    };

  }, [messages, currentChatId, isLoading, conversationSessionId, isTemporaryChatEnabled]);

  /**
   * Composer send. In Presentation mode a NEW deck is generated straight away with the
   * theme (and layout style) picked next to the Presentation bubble. Files attached in the
   * composer ground the deck; with none, APEX builds it from the prompt.
   */
  const handleComposerSend = (content: string, files?: File[], sessionId?: string, hint?: string | null) => {
    const sid = sessionId || conversationSessionId;
    if (selectedMode === "presentation" && pptWizardEnabled && !hasActiveDeck && !isLoading) {
      const pptOptions: PptWizardOptions = {
        template: pptTheme?.id ?? "auto",
        sourceMode: files && files.length > 0 ? "documents" : "none",
        forceNew: true,
        layoutBias: pptLayoutBias,
        bgStyle: "auto",
      };
      handleSendMessage(content, files, sid, hint, undefined, pptOptions);
      return;
    }
    handleSendMessage(content, files, sid, hint);
  };

  const handleSendMessage = async (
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
          for await (const chunk of parseChatStream(stream)) {
            if ("agent" in chunk && chunk.agent) {
              const ev = chunk as { agent: true; eventType: string; data: Record<string, unknown> };
              if (ev.eventType === "start" && ev.data.chat_id) {
                setCurrentChatId(ev.data.chat_id as string);
              }
            } else {
              const legacy = chunk as { type?: string; chat_id?: string; done?: boolean };
              if (legacy.type === "start" && legacy.chat_id) {
                setCurrentChatId(legacy.chat_id);
              }
            }
            const ended = applyChatStreamChunk(
              chunk,
              assistantMessageId,
              setMessages,
              setIsLoading,
              isSendingMessageRef
            );
            if (ended) return;
          }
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

  const handleRegenerate = async () => {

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

  // Handle summary generation from dialog

  const handleSummaryGenerate = async (hint: string) => {

    // Find the last user message to resend with hint

    const lastUserMessage = [...messages].reverse().find(m => m.role === "user");

    if (lastUserMessage) {

      // Remove the last assistant message (which contained the command)

      setMessages((prev) => prev.slice(0, -1));

      // Extract content without file info

      const content = lastUserMessage.content.replace(/\n\[Attached: .+?\]$/, '').trim();

      // Extract file names if any for context

      const attachedMatch = lastUserMessage.content.match(/\n\[Attached: (.+?)\]$/);

      const fileNames = attachedMatch ? attachedMatch[1].split(", ") : [];

      const storedIds = lastUserMessage.attachmentFileIds;
      const context =
        storedIds && storedIds.length > 0
          ? storedIds
          : fileNames.length > 0
            ? fileNames
            : undefined;

      const filesForChatHint =
        storedIds && storedIds.length > 0
          ? storedIds.map((id, i) => ({
              filename: lastUserMessage.attachmentFileNames?.[i] ?? id,
              content_type: "document",
            }))
          : undefined;

      setIsLoading(true);

      // Create assistant message for streaming

      const assistantMessageId = (Date.now() + 1).toString();

      const assistantMessage: Message = {
        id: assistantMessageId,
        role: "assistant",
        content: "",
      };

      setMessages((prev) => [...prev, assistantMessage]);

      // Stream LLM response with hint

      const streamLLMResponse = async () => {
        const epochAtStreamStart = threadNavEpochRef.current;

        try {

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

          const hintMode =
            selectedMode === "presentation"
              ? "ppt"
              : selectedMode === "deep research"
                ? "research"
                : "chat";

          const hintRouting = normalizeHeavyModesForMessage(
            hint || "",
            hintMode,
            detailedAnswer,
            { hasAttachments: (storedIds?.length ?? 0) > 0 || fileNames.length > 0 }
          );
          const lastUserMsg = [...messages].reverse().find((m) => m.role === "user");
          const regenPptOptions = lastUserMsg?.pptOptions;

          const response = await fetch('/api/chat', {
            
            method: 'POST',
            headers,
            body: JSON.stringify({
              messageText: "", // Empty string when hint is provided
              conversationId: currentChatId || sessionIdToUse,
              context: context,
              hint: hint, // Send the hint parameter
              loginId: getLoginId(),
              sessionId: sessionIdToUse,
              files: filesForChatHint,
              tool_id: 'chatbot',
              mode: hintRouting.mode,
              detailed: hintRouting.detailed,
              ppt_options: regenPptOptions
                ? {
                    template: regenPptOptions.template,
                    source_mode: regenPptOptions.sourceMode,
                    force_new: true,
                    layout_bias: regenPptOptions.layoutBias ?? "auto",
                    bg_style: regenPptOptions.bgStyle ?? "auto",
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
          for await (const chunk of parseChatStream(stream)) {
            if ("agent" in chunk && chunk.agent) {
              const ev = chunk as { agent: true; eventType: string; data: Record<string, unknown> };
              if (ev.eventType === "start" && ev.data.chat_id) {
                setCurrentChatId(ev.data.chat_id as string);
              }
            } else {
              const legacy = chunk as { type?: string; chat_id?: string };
              if (legacy.type === "start" && legacy.chat_id) {
                setCurrentChatId(legacy.chat_id);
              }
            }
            const ended = applyChatStreamChunk(
              chunk,
              assistantMessageId,
              setMessages,
              setIsLoading,
              isSendingMessageRef
            );
            if (ended) return;
          }

          setIsLoading(false);

        } catch (error) {

          console.error('Streaming error:', error);

          if (epochAtStreamStart !== threadNavEpochRef.current) {
            setIsLoading(false);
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

        }

      };

      streamLLMResponse();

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
        for await (const chunk of parseChatStream(stream)) {
          if ("agent" in chunk && chunk.agent) {
            const ev = chunk as { agent: true; eventType: string; data: Record<string, unknown> };
            if (ev.eventType === "start" && ev.data.chat_id) {
              setCurrentChatId(ev.data.chat_id as string);
            }
          } else {
            const legacy = chunk as { type?: string; chat_id?: string };
            if (legacy.type === "start" && legacy.chat_id) {
              setCurrentChatId(legacy.chat_id);
            }
          }
          const ended = applyChatStreamChunk(
            chunk,
            assistantMessageId,
            setMessages,
            setIsLoading,
            isSendingMessageRef
          );
          if (ended) return;
        }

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

  // Listen for reset events (New Chat button)

  useEffect(() => {

    const handleReset = async () => {

      // Create a new session ID for the new chat

      createNewSessionId();

      // const newChat = await createNewChat();

      setCurrentChatId(null);

      setMessages([]);

      setConversationSessionId(null); // Clear conversation sessionId for new chat

      setIsLoading(false);

      setSelectedMode(null); // Reset selected mode when new chat is clicked

      setSuggestedPrompt(""); // Clear suggested prompt when new chat is clicked

      // Clear dual LLM responses when starting a new chat
      setDualLLMResponses(null);
      setDualLLMMessage(null);

      // Reset temporary chat state when starting a new chat
      // The temporary chat mode itself is managed by the context, but we clear local state

      if (onChatChange) {

        // onChatChange(newChat.id);

      }

    };

    window.addEventListener("newChat", handleReset);

    return () => window.removeEventListener("newChat", handleReset);

  }, [onChatChange]);

  // Listen for temporary chat toggle events from Header
  useEffect(() => {
    const handleToggleTempChat = () => {
      // This would toggle the temporary chat mode
      // For now, we'll just log it to show the integration is working
      console.log("Temporary chat toggle event received");
      // In a real implementation, this would show/hide the temporary chat UI
    };
    window.addEventListener("toggleTempChat", handleToggleTempChat);
    return () => window.removeEventListener("toggleTempChat", handleToggleTempChat);
  }, []);

  const hasMessages = messages.length > 0;

  // Fill remaining main area below header — parent main uses pt + h-[100dvh] (border-box)
  const containerHeight = "h-full min-h-0";

  const checkBubbleScrollPosition = useCallback(() => {

    if (bubbleScrollContainerRef.current) {

      const { scrollLeft, scrollWidth, clientWidth } = bubbleScrollContainerRef.current;

      const isAtStart = scrollLeft <= 0

      const isAtEnd = scrollLeft + clientWidth >= scrollWidth - 1; // -1 for rounding errors

      setCanScrollLeft(!isAtStart);

      setCanScrollRight(!isAtEnd);

    }

  }, []);

  const scrollBubblesLeft = useCallback(() => {

    if (bubbleScrollContainerRef.current) {

      bubbleScrollContainerRef.current.scrollBy({
        left: -200, // Scroll amount for bubbles
        behavior: "smooth",
      });

      setTimeout(checkBubbleScrollPosition, 100);

    }

  }, [checkBubbleScrollPosition]);

  const scrollBubblesRight = useCallback(() => {

    if (bubbleScrollContainerRef.current) {

      bubbleScrollContainerRef.current.scrollBy({
        left: 200, // Scroll amount for bubbles
        behavior: "smooth",
      });

      setTimeout(checkBubbleScrollPosition, 100);

    }

  }, [checkBubbleScrollPosition]);

  // Listen to scroll events to update arrow button states

  useEffect(() => {

    const scrollContainer = bubbleScrollContainerRef.current;

    if (!scrollContainer) return;

    // Check initial position

    checkBubbleScrollPosition();

    // Listen to scroll events

    scrollContainer.addEventListener('scroll', checkBubbleScrollPosition);

    // Also check on resize (in case container size changes)

    const resizeObserver = new ResizeObserver(checkBubbleScrollPosition);

    resizeObserver.observe(scrollContainer);

    return () => {
      scrollContainer.removeEventListener('scroll', checkBubbleScrollPosition);
      resizeObserver.disconnect();
    };

  }, [checkBubbleScrollPosition, hasMessages]);

  // After APEX GUIDE finishes, scroll quick-action bubbles back to the start (Email, etc.)
  useEffect(() => {
    const onTourEnded = () => {
      const el = bubbleScrollContainerRef.current;
      if (!el) return;
      el.scrollTo({ left: 0, behavior: "smooth" });
      window.setTimeout(() => checkBubbleScrollPosition(), 250);
    };
    window.addEventListener("apex-tour-ended", onTourEnded);
    return () => window.removeEventListener("apex-tour-ended", onTourEnded);
  }, [checkBubbleScrollPosition]);

  const BUBBLE_COLORS: Record<string, string> = {
    "email assistant": "#312B8B",
    "pdf summary": "#E16B6B",
    "code debugger": "#3B82F6",
    "meeting notes": "#7C3AED",
    "presentation": "#D97706",
    "deep research": "#0EA5E9",
    "content creation": "#EC4899",
    "root cause analysis": "#DC2626",
    "requirement analysis": "#059669",
    "professional rephrase": "#8B5CF6",
    "learning assistant": "#F59E0B",
    "client communication": "#0284C7",
    "text-difference": "#10B981",
    "mcp-connector": "#7C3AED",
    "image-generation": "#DB2777"
  };

  const getModeLabel = (mode: string): string => {
    const labels: Record<string, string> = {
      "email assistant": "Email Assistant",
      "pdf summary": "PDF Summary",
      "code debugger": "Code Debugger",
      "meeting notes": "Meeting Notes",
      "presentation": "Presentation",
      "deep research": "Deep Research",
      "content creation": "Content Creation",
      "root cause analysis": "Root Cause Analysis",
      "requirement analysis": "Requirement Analysis",
      "professional rephrase": "Professional Rephrase",
      "learning assistant": "Learning Assistant",
      "client communication": "Client Communication",
      "text-difference": "Text Difference",
      "mcp-connector": "MCP Connector",
      "image-generation": "Image generation"
    };
    return labels[mode] ?? mode;
  };

  const getModeIcon = (mode: string, size = "h-3 w-3"): React.ReactNode => {
    const cls = `${size} text-white`;
    switch (mode) {
      case "email assistant": return <Mail className={cls} />;
      case "presentation": return <Presentation className={cls} />;
      case "pdf summary": return <FileText className={cls} />;
      case "code debugger": return <Code className={cls} />;
      case "meeting notes": return <ClipboardList className={cls} />;
      case "deep research": return <BookOpen className={cls} />;
      case "content creation": return <Pencil className={cls} />;
      case "root cause analysis": return <AlertTriangle className={cls} />;
      case "requirement analysis": return <ClipboardCheck className={cls} />;
      case "professional rephrase": return <RefreshCw className={cls} />;
      case "learning assistant": return <GraduationCap className={cls} />;
      case "client communication": return <Headphones className={cls} />;
      case "text-difference": return <FileText className={cls} />;
      case "mcp-connector": return <FileText className={cls} />;
      case "image-generation": return <Image className={cls} />;
      default: return <Check className={cls} />; // Return a default icon instead of null
    }
  };

  const getGridIcon = (mode: string): React.ReactNode => {
    const cls = "h-5 w-5 text-[#312B8B]";
    switch (mode) {
      case "email assistant": return <Mail className={cls} />;
      case "presentation": return <Presentation className={cls} />;
      case "pdf summary": return <FileText className={cls} />;
      case "code debugger": return <Code className={cls} />;
      case "meeting notes": return <ClipboardList className={cls} />;
      case "deep research": return <BookOpen className={cls} />;
      case "content creation": return <Pencil className={cls} />;
      case "root cause analysis": return <AlertTriangle className={cls} />;
      case "requirement analysis": return <ClipboardCheck className={cls} />;
      case "professional rephrase": return <RefreshCw className={cls} />;
      case "learning assistant": return <GraduationCap className={cls} />;
      case "client communication": return <Headphones className={cls} />;
      case "text-difference": return <FileText className={cls} />;
      case "mcp-connector": return <FileText className={cls} />;
      case "image-generation": return <Image className={cls} />;
      default: return <Check className={cls} />; // Return a default icon instead of null
    }
  };

  const FEATURE_LIST = [
    { mode: "email assistant", label: "Email Assistant", tooltip: "Assistant to help you write emails" },
    { mode: "presentation", label: "Presentation", tooltip: "Create professional presentations" },
    { mode: "pdf summary", label: "PDF Summary", tooltip: "Summarize PDF documents" },
    { mode: "meeting notes", label: "Meeting Notes", tooltip: "Summarize and organize meeting notes" },
   // { mode: "code debugger", label: "Code Debugger", tooltip: "Debug and fix code issues" },
    { mode: "deep research", label: "Deep Research", tooltip: "Conduct in-depth research on any topic" },
    { mode: "content creation", label: "Content Creation", tooltip: "Create engaging content for any purpose" },
    { mode: "root cause analysis", label: "Root Cause Analysis", tooltip: "Generate RCA documents with corrective actions" },
    { mode: "requirement analysis", label: "Requirement Analysis", tooltip: "Review BRDs and identify gaps and risks" },
    { mode: "professional rephrase", label: "Professional Rephrase", tooltip: "Rewrite messages professionally" },
    { mode: "learning assistant", label: "Learning Assistant", tooltip: "Learn topics with examples and best practices" },
    { mode: "client communication", label: "Client Communication", tooltip: "Draft customer-friendly responses" },
    { mode: "text-difference", label: "Text Difference", tooltip: "Compare original and changed text or code" },
    { mode: "mcp-connector", label: "MCP Connector", tooltip: "Connect to NSE India data sources" },
    { mode: "image-generation", label: "Image generation", tooltip: "Open the image generation tool" },
  ];
  const PINNED_MODES = ["email assistant", "presentation", "pdf summary", "meeting notes"];

  const MODE_SAMPLE_PROMPTS: Record<string, string> = {
    "email assistant": "Draft a professional email to stakeholders about a delayed release and revised timeline.",
    "pdf summary": "Analyze this PDF and provide an executive summary with key points, risks, and action items.",
    "meeting notes": "Convert these notes into structured MOM with action items and owners.",
    "code debugger": "Analyze this code, identify issues, explain the root cause, and provide fixes.",
    "presentation": "Create a professional presentation with slide titles, content, and speaker notes.",
    "deep research": "Conduct detailed research and provide findings, comparisons, trends, and recommendations.",
    "content creation": "Create engaging, professional content optimized for the target audience.",
    "root cause analysis": "Generate an RCA document with impact, root cause, and corrective actions.",
    "requirement analysis": "Review this BRD and identify gaps, risks, and clarification questions.",
    "professional rephrase": "Rewrite this message to be professional, concise, and polite.",
    "learning assistant": "Explain this topic with simple examples and best practices.",
    "client communication": "Draft a customer-friendly response to this support escalation.",
    "text-difference": "Paste original text in the first area and modified text in the second area to compare differences",
    "mcp-connector": "Query NSE India data sources for CXOs, Board of Directors, and other corporate information",
    "image-generation": "A photorealistic product photo of a smartwatch on a marble desk, soft studio lighting"
  };

  const SUGGESTED_PROMPTS = [
    "Summarize this meeting into action items",
    "Create a weekly work plan for me",
    "Draft a professional email reply",
    "Turn my rough notes into clean documentation",
  ];

  // Figma pill bubble: [colored circle] [label] inside a warm cream rounded pill

  const renderBubble = (
    mode: string,
    label: string,
    icon: React.ReactNode,
    _iconColor: string,
    tooltipText: string,
    buttonClassName = ""
  ) => {
    const isSelected = selectedMode === mode;
    const bgColor = BUBBLE_COLORS[mode] ?? "#6B7280";

    return (
      <Tooltip key={mode}>
        <TooltipTrigger asChild>
          <button
            onClick={(e) => {
              e.stopPropagation();
              const nextMode = isSelected ? null : mode;
              setSelectedMode(nextMode);
              setSuggestedPrompt(nextMode ? (MODE_SAMPLE_PROMPTS[nextMode] ?? "") : "");
              setIsBubbleOpen(false);
              setTimeout(checkBubbleScrollPosition, 300);
            }}
            className={cn(
              "flex flex-row items-center min-w-0 rounded-full transition-all duration-200 cursor-pointer",
              "w-full [&_svg]:size-3 sm:[&_svg]:size-3.5 lg:[&_svg]:size-4",
              buttonClassName,
              isSelected
                ? "bg-primary"
                : "bg-[#F5F0EE] dark:bg-gray-700 hover:bg-[#ECE6E3] dark:hover:bg-gray-600"
            )}
          >
            {/* Colored circle — compact icon */}
            <div
              className="flex-shrink-0 w-6 h-6 sm:w-7 sm:h-7 md:w-8 md:h-8 rounded-full flex items-center justify-center m-0.5 sm:m-1"
              style={{ backgroundColor: bgColor }}
            >
              {icon}
            </div>

            {/* Label — larger readable text, minimal padding */}
            <span className={cn(
              "text-xs sm:text-sm font-medium whitespace-nowrap pl-0.5 sm:pl-1 flex-1 min-w-0 text-center leading-tight",
              isSelected ? "text-white pr-0.5 sm:pr-1" : "text-gray-700 dark:text-gray-200 pr-1 sm:pr-1.5"
            )}>
              {label}
            </span>

            {/* × deselect indicator — only when selected */}
            {isSelected && (
              <span className="pr-1.5 sm:pr-2 text-white/70 text-sm leading-none select-none">×</span>
            )}
          </button>
        </TooltipTrigger>
        <TooltipContent>
          <p>{tooltipText}</p>
        </TooltipContent>
      </Tooltip>
    );
  };
  const renderFeaturesPanel = () => (
    <div className="content-container mb-2 min-[1920px]:mb-3 rounded-2xl border border-gray-200 dark:border-gray-700 bg-white dark:bg-gray-800 shadow-sm dark:shadow-none overflow-y-auto flex flex-col features-list-panel">
      <div className="flex items-center gap-2 px-3 py-2 sm:px-4 sm:py-2.5 min-[1920px]:px-6 min-[1920px]:py-4 flex-shrink-0 sticky top-0 z-10 bg-white dark:bg-gray-800">
        <span className="text-amber-400 text-base min-[1920px]:text-xl leading-none select-none">✦</span>
        <span className="text-sm min-[1920px]:text-[17px] font-bold text-[#4F46B8] dark:text-[#9D96E3]">Features list</span>
      </div>
      <div className="border-t border-gray-100 dark:border-gray-700 flex-shrink-0" />
      <div className="grid grid-cols-2 sm:grid-cols-4 gap-x-3 gap-y-2 sm:gap-x-4 sm:gap-y-2.5 min-[1920px]:gap-x-6 min-[1920px]:gap-y-5 px-3 py-2.5 sm:px-4 min-[1920px]:px-6 min-[1920px]:py-5 overflow-y-auto overscroll-contain min-h-0">
        {FEATURE_LIST.map((f) => (
          <button
            key={f.mode}
            type="button"
            onClick={() => {
              if (f.mode === "text-difference") {
                window.location.href = "/text-difference";
              } else if (f.mode === "mcp-connector") {
                setIsMCPConnectorOpen(true);
                setIsBubbleOpen(false);
              } else if (f.mode === "image-generation") {
                openImageGeneration();
                setIsBubbleOpen(false);
              } else {
                setSelectedMode(f.mode);
                setSuggestedPrompt(MODE_SAMPLE_PROMPTS[f.mode] ?? "");
                setIsBubbleOpen(false);
              }
            }}
            className="flex items-center gap-2 hover:opacity-75 transition-opacity text-left min-w-0"
          >
            <div className="w-4 h-4 min-[1920px]:w-5 min-[1920px]:h-5 flex items-center justify-center flex-shrink-0">
              {getGridIcon(f.mode)}
            </div>
            <span className="text-xs min-[1920px]:text-sm text-[#3F3A7A] dark:text-gray-300 truncate">{f.label}</span>
          </button>
        ))}
      </div>
    </div>
  );

  const renderGridToggle = () =>
    isBubbleOpen ? (
      <button
        type="button"
        onClick={() => setIsBubbleOpen(false)}
        className="flex-shrink-0 w-7 h-7 sm:w-8 sm:h-8 rounded-lg flex items-center justify-center border border-gray-200 dark:border-gray-600 bg-white dark:bg-gray-800 hover:bg-gray-50 dark:hover:bg-gray-700 transition-all duration-200"
        aria-label="Close features"
      >
        <X className="h-4 w-4 sm:h-5 sm:w-5 text-gray-500 dark:text-gray-400" />
      </button>
    ) : (
      <button
        type="button"
        onClick={() => setIsBubbleOpen(true)}
        className="flex-shrink-0 w-7 h-7 sm:w-8 sm:h-8 rounded-lg flex items-center justify-center text-white transition-all duration-200"
        style={{ backgroundColor: "#312B8B" }}
        aria-label="Open features list"
      >
        <LayoutGrid className="h-4 w-4 sm:h-5 sm:w-5" />
      </button>
    );

  const renderPillsRow = (includeTourIds = false) => (
    <TooltipProvider>
      <div className="flex mb-2 sm:mb-3 items-center gap-0.5 sm:gap-1 content-container min-w-0">
        {selectedMode ? (
          <div className="flex-shrink-0 flex items-center">
          {renderBubble(selectedMode, getModeLabel(selectedMode), getModeIcon(selectedMode, "h-5 w-5 text-white"), "", "")}
        </div>
        ) : (
          <div
            ref={bubbleScrollContainerRef}
            className="grid flex-1 min-w-0 grid-cols-4 gap-0.5 sm:gap-1"
          >
            <div id={includeTourIds ? "tour-email-assistant" : undefined} className="min-w-0">
              {renderBubble("email assistant", "Email Assistant", <Mail className="text-white" />, "", "Assistant to help you write emails")}
            </div>
            <div id={includeTourIds ? "tour-presentation" : undefined} className="min-w-0">
              {renderBubble("presentation", "Presentation", <Presentation className="text-white" />, "", "Create professional presentations")}
            </div>
            <div id={includeTourIds ? "tour-pdf-summary" : undefined} className="min-w-0">
              {renderBubble("pdf summary", "PDF Summary", <FileText className="text-white" />, "", "Summarize PDF documents")}
            </div>
            <div id={includeTourIds ? "tour-meeting-notes" : undefined} className="min-w-0">
              {renderBubble("meeting notes", "Meeting Notes", <ClipboardList className="text-white" />, "", "Summarize and organize meeting notes")}
            </div>
          </div>
        )}
        {/* New deck: the pick is used at generation. Open deck: it is sent as a theme change. */}
        {selectedMode === "presentation" && pptWizardEnabled && (
          <div className="mx-1 flex min-w-0">
            <ThemePicker
              templates={pptTemplates}
              value={(hasActiveDeck ? deckTheme : pptTheme)?.id ?? "auto"}
              onChange={handlePptThemeChange}
              layoutBias={pptLayoutBias}
              onLayoutBiasChange={setPptLayoutBias}
              onApplyToDeck={
                hasActiveDeck
                  ? (t) => handleSendMessage(`Change theme to ${t.label}`, undefined, conversationSessionId ?? undefined, null)
                  : undefined
              }
              applyDisabled={isLoading}
            />
          </div>
        )}
        {renderGridToggle()}
      </div>
    </TooltipProvider>
  );

  const handleFeatureSelect = (mode: string) => {
    if (mode === "text-difference") {
      window.location.href = "/text-difference";
    } else if (mode === "mcp-connector") {
      setIsMCPConnectorOpen(true);
      setIsBubbleOpen(false);
    } else if (mode === "image-generation") {
      openImageGeneration();
      setIsBubbleOpen(false);
    } else {
      setSelectedMode(mode);
      setSuggestedPrompt(MODE_SAMPLE_PROMPTS[mode] ?? "");
      setIsBubbleOpen(false);
    }
  };

  const renderFeaturesGridRows = () =>
    [0, 4, 8, 12].map((start) => {
      const row = FEATURE_LIST.slice(start, start + 4);
      if (row.length === 0) return null;
      return (
        <React.Fragment key={start}>
          <div className="border-t border-gray-100 dark:border-gray-700" />
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-x-4 gap-y-3 sm:gap-y-0 px-4 sm:px-6 py-4 sm:py-5">
            {row.map((f) => (
              <button
                key={f.mode}
                type="button"
                onClick={() => handleFeatureSelect(f.mode)}
                className="flex items-center gap-2.5 hover:opacity-75 transition-opacity text-left"
              >
                {getGridIcon(f.mode)}
                <span className="text-sm text-gray-700 dark:text-gray-300 truncate min-w-0">{f.label}</span>
              </button>
            ))}
          </div>
        </React.Fragment>
      );
    });

  const renderWelcomeFeaturesPanel = () => (
    <div className="content-container mb-3 rounded-2xl border border-gray-200 dark:border-gray-700 bg-white dark:bg-gray-800 shadow-sm dark:shadow-none overflow-hidden">
      <div className="flex items-center gap-2.5 px-4 sm:px-6 py-4">
        <span className="text-amber-400 text-xl leading-none select-none">✦</span>
        <span className="text-[17px] font-bold text-[#4F46B8] dark:text-[#9D96E3]">Features list</span>
      </div>
      {renderFeaturesGridRows()}
    </div>
  );

  const renderChatFeaturesPanel = () => (
    <div className="content-container mb-3 rounded-2xl border border-100 dark:border-gray-700 bg-white dark:bg-gray-800 shadow-lg dark:shadow-none overflow-hidden">
      <div className="flex items-center gap-2.5 px-6 py-4">
        <span className="text-amber-400 text-xl leading-none select-none">✦</span>
        <span className="text-[17px] font-bold text-[#4F46B8] dark:text-[#9D96E3]">Features list</span>
      </div>
      {renderFeaturesGridRows()}
      <div className="border-t border-gray-100 dark:border-gray-700" />
      <div
        ref={bubbleScrollContainerRef}
        className="flex items-center gap-2.5 px-4 py-3 overflow-x-auto scrollbar-hide"
        style={{ scrollbarWidth: "none", msOverflowStyle: "none" }}
      >
        {FEATURE_LIST.filter((f) => PINNED_MODES.includes(f.mode)).map((f) => {
          const isSelected = selectedMode === f.mode;
          return (
            <button
              key={f.mode}
              type="button"
              onClick={() => {
                const nextMode = isSelected ? null : f.mode;
                setSelectedMode(nextMode);
                setSuggestedPrompt(nextMode ? (MODE_SAMPLE_PROMPTS[nextMode] ?? "") : "");
                if (!isSelected) setIsBubbleOpen(false);
              }}
              className={cn(
                "flex items-center flex-shrink-0 rounded-full border transition-all duration-200",
                isSelected ? "border-primary/40 bg-primary/5" : "border-gray-100 dark:border-gray-600 bg-[#F5F0EE] dark:bg-gray-700 hover:bg-[#ECE6E3] dark:hover:bg-gray-600"
              )}
            >
              <div
                className="w-14 h-14 rounded-full flex-shrink-0 flex items-center justify-center m-[6px]"
                style={{ backgroundColor: BUBBLE_COLORS[f.mode] ?? "#6B7280" }}
              >
                {getModeIcon(f.mode, "h-6 w-6")}
              </div>
              <span className="text-sm font-medium text-gray-600 dark:text-gray-300 pr-5 pl-2 whitespace-nowrap">{f.label}</span>
            </button>
          );
        })}
        <button
          type="button"
          onClick={() => setIsBubbleOpen(false)}
          className="flex-shrink-0 w-[68px] h-[68px] rounded-full border border-gray-200 dark:border-gray-600 bg-white dark:bg-gray-800 flex items-center justify-center hover:bg-gray-50 dark:hover:bg-gray-700 transition-colors"
          aria-label="Close features"
        >
          <X className="h-5 w-5 text-gray-400 dark:text-gray-400" />
        </button>
      </div>
    </div>
  );

  return (

    <div className={cn("flex flex-col relative transition-all duration-300 overflow-hidden min-h-0", containerHeight)}>

      {/* MCP Connector Modal */}
      <MCPConnectorModal
        isOpen={isMCPConnectorOpen}
        onClose={() => setIsMCPConnectorOpen(false)}
        onAskInChat={(prompt) => {
          setIsMCPConnectorOpen(false);
          setSuggestedPrompt(prompt);
        }}
      />

      {hasMessages ? (

        <div className="flex-1 overflow-hidden">

          <ChatArea
            messages={messages}
            isLoading={isLoading}
            onRegenerate={handleRegenerate}
            onEditMessage={handleEditMessage}
            onSummaryGenerate={handleSummaryGenerate}
            onScrollChange={onScrollChange}
            onFollowUpClick={(question) =>
              handleSendMessage(question, undefined, conversationSessionId, null)
            }
            chatTitle={chatTitle}
            dualLLMResponses={dualLLMResponses}
            onDualLLMSelect={(selected) => {
              // Commit the selection: drop the unselected placeholder from
              // `messages` and close the dual view so the chosen response is
              // shown in the normal chat ("back page") and the conversation
              // continues with it.
              commitDualLLMSelection(selected);
              setDualLLMResponses(null);
            }}
            onDualLLMDismiss={() => {
              commitDualLLMSelection();
              setDualLLMResponses(null);
            }}
          />

        </div>

      ) : (

        /* ── Welcome screen: greeting + chips + features panel + input ── */
        <div className="flex-1 grid min-h-0 grid-rows-[1fr_auto] overflow-hidden">

          {/* Greeting — dual spacers keep content centered on tall screens; scrolls when tight */}
          <div className="min-h-0 overflow-y-auto overscroll-contain">
            <div className="min-h-full flex flex-col">
              <div className="flex-1 min-h-4 short:min-h-0" aria-hidden />
              <div className="content-container w-full flex-shrink-0 py-2 sm:py-4">
                {isTemporaryChatEnabled ? (
                  <div className="mb-2 sm:mb-4 short:mb-2">
                    <h1 className="text-lg short:text-lg sm:text-2xl lg:text-[32px] font-bold text-[#16124a] dark:text-gray-100 leading-tight">
                      Temporary Chat
                    </h1>
                    <p className="text-xs sm:text-sm text-[#6B5FA6] dark:text-gray-400 font-medium mt-0.5 sm:mt-1">
                      This chat won't appear in history
                    </p>
                  </div>
                ) : (
                  <>
                    <div className="mb-2 sm:mb-4 short:mb-2">
                      <h1 className="text-lg short:text-lg sm:text-2xl lg:text-[32px] font-bold text-[#16124a] dark:text-gray-100 leading-tight">
                        Hi <span className="text-[#4F46B8] dark:text-[#9D96E3]">{getTimeBasedGreeting()}</span>
                      </h1>
                      <p className="text-xs sm:text-sm text-[#6B5FA6] dark:text-gray-400 font-medium mt-0.5 sm:mt-1">
                        Where Should we start?
                      </p>
                    </div>
                    <div className="flex flex-col items-start gap-1 short:gap-1 sm:gap-1.5">
                      {SUGGESTED_PROMPTS.map((prompt) => (
                        <button
                          key={prompt}
                          type="button"
                          onClick={() => setSuggestedPrompt(prompt)}
                          className={cn(
                            "text-left px-3 py-1.5 sm:px-3.5 sm:py-2 rounded-full border max-w-full",
                            "border-gray-200 dark:border-gray-600",
                            "bg-white dark:bg-gray-800",
                            "text-gray-600 dark:text-gray-300 text-[11px] xs:text-xs sm:text-sm leading-snug whitespace-normal break-words max-w-full",
                            "hover:border-[#4F46B8]/40 hover:bg-[#4F46B8]/5 hover:text-[#4F46B8]",
                            "dark:hover:border-[#7C75D4]/50 dark:hover:bg-[#4F46B8]/10 dark:hover:text-[#9D96E3]",
                            "transition-all duration-200 shadow-sm dark:shadow-none"
                          )}
                        >
                          {prompt}
                        </button>
                      ))}
                    </div>
                  </>
                )}
              </div>
              <div className="flex-1 min-h-4 short:min-h-0" aria-hidden />
            </div>
          </div>

          {/* Bottom bar: pinned — does not push page scroll */}
          <div className="flex-shrink-0 pb-2 short:pb-1 sm:pb-4 w-full min-h-0">

            {/* Features list card — white card with dividers matching Figma design */}
            {isBubbleOpen && renderWelcomeFeaturesPanel()}
            {renderPillsRow(true)}

            <ChatInput
              onSendMessage={handleComposerSend}
              onCheck={(message) => handleCheck(message)}
              sendDisabled={isLoading}
              sessionId={conversationSessionId}
              selectedMode={selectedMode}
              onModeChange={setSelectedMode}
              detailedAnswer={detailedAnswer}
              onDetailedAnswerChange={setDetailedAnswer}
              suggestedPrompt={suggestedPrompt}
              hasActiveDeck={hasActiveDeck}
              pptWizardEnabled={pptWizardEnabled}
            />
            {/* Disclaimer — hidden on short viewports to avoid pushing input up */}
            <div className={cn("px-4 pt-1 pb-2 short:hidden sm:pt-2 sm:pb-4", isBubbleOpen && "laptop:hidden")}>
              <div className="text-xs content-container">
                <p className="mb-1 font-medium" style={{ color: mounted && theme === "dark" ? "#A5B4FC" : "#4F46B8" }}>Disclaimer: This content is AI-generated by the APEX platform and is provided for informational purposes only. It may contain errors or omissions and does not constitute financial, legal, or regulatory advice. Users must independently verify all information before relying on it.</p>
              </div>
            </div>

          </div>

        </div>

      )}

      {/* Fixed bottom section with input - fixed to viewport */}

      {hasMessages && (

        <>

          {/* Combined fixed bottom section - input */}

          <div
            ref={composerRef}
            data-composer-root
            className={cn(
              "fixed bottom-0 left-0 right-0 z-20 bg-background transition-[left,right] duration-300",
              "max-h-[calc(100dvh-var(--header-offset))] overflow-hidden flex flex-col",
              isSidebarOpen && "sm:left-[var(--sidebar-width)]",
              // Shrink the composer (feature pills + input) while the PDF preview side panel is open
              // (lg+ only: below that the 450px panel + sidebar would not fit, so it stays an overlay)
              "lg:right-[var(--pdf-panel-width,0px)]"
            )}
          >

            {/* ChatInput */}

            <div className="px-3 sm:px-6 pb-3 sm:pb-4 min-[1100px]:pb-6 pt-0 flex flex-col min-h-0 max-h-full overflow-hidden">

              {/* ── Expanded: Features list panel ── */}
              {isBubbleOpen && renderChatFeaturesPanel()}
              {!isBubbleOpen && renderPillsRow(false)}

              <div className="flex-shrink-0">
              <ChatInput
                onSendMessage={handleComposerSend}
                onCheck={(message) => handleCheck(message)}
                sendDisabled={isLoading}
                sessionId={conversationSessionId}
                selectedMode={selectedMode}
                onModeChange={setSelectedMode}
                detailedAnswer={detailedAnswer}
                onDetailedAnswerChange={setDetailedAnswer}
                suggestedPrompt={suggestedPrompt}
                hasActiveDeck={hasActiveDeck}
                pptWizardEnabled={pptWizardEnabled}
                autoFocus
              />

              {/* Disclaimer — hidden on short viewports */}
              <div className={cn("px-4 pt-1 pb-2 short:hidden sm:pt-2 sm:pb-4 flex-shrink-0", isBubbleOpen && "laptop:hidden")}>
                <div className="text-xs content-container">
                  <p className="mb-1 font-medium" style={{ color: mounted && theme === "dark" ? "#A5B4FC" : "#4F46B8" }}>Disclaimer: This content is AI-generated by the APEX platform and is provided for informational purposes only. It may contain errors or omissions and does not constitute financial, legal, or regulatory advice. Users must independently verify all information before relying on it.
                  </p>
                  {/*<p className="text-xs leading-relaxed" style={{ color: mounted && theme === "dark" ? "#A5B4FC" : "#4F46B8" }}></p>*/}

                </div>
              </div>
              </div>
            </div>

          </div>

        </>

      )}

    </div>

  );

}
