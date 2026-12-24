"use client";

import { useState, useEffect, useRef, useCallback } from "react";
import { MCPConnectorModal } from "@/features/chat/MCPConnectorModal";

import React from "react";

import "@/features/chat/WelcomeScreen.css";

import { useTheme } from "next-themes";

import { ChatInput } from "@/features/chat/ChatInput";

import { ChatArea, Message } from "@/features/chat/ChatArea";

import { ChatSession, saveChat, getChatById } from "@/lib/chat/chat-storage";

import {
  heuristicSidebarTitle,
  fetchSuggestedChatTitle,
  isWeakSidebarTitle,
  stripAttachments,
} from "@/lib/chat/chat-title";

import { messageThreadFingerprint } from "@/lib/chat/message-fingerprint";

import { getJWTToken } from "@/lib/api/api-client";

import {
  getSessionId,
  createNewSessionId,
} from "@/lib/api/api-client-helpers";

import { Button } from "@/components/ui/button";

import { Mail, FileText, X, ClipboardList, ChevronLeft, ChevronRight, Presentation, LayoutGrid, Moon, Eye, EyeOff, Lock } from "lucide-react";
import { useKnowledgeBaseStatus } from "@/features/knowledge-base/useKnowledgeBaseStatus";

import { useTemporaryChat } from "@/context/TemporaryChatContext";

import { cn } from "@/lib/utils";

import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from "@/components/ui/tooltip";

import { useToast } from "@/hooks/use-toast";

import { useElementCssVar } from "@/hooks/use-element-css-var";

import { PptWizardOptions } from "@/features/presentation/types";
import type { PptLayoutBias } from "@/lib/ppt-design-options";
import { ThemePicker } from "@/features/presentation/ThemePicker";
import { usePptTemplates } from "@/hooks/use-ppt-templates";
import { FALLBACK_TEMPLATES } from "@/lib/ppt-templates";
import { getLastUsedTemplate, setLastUsedTemplate } from "@/lib/ppt-wizard-storage";

import { getConfig } from "@/lib/config";

import { getTimeBasedGreeting } from "@/lib/time-based-greeting";
import { makeHandleCheck } from "@/features/chat/welcome-screen/dual-llm-check";
import { makeHandleSendMessage, makeHandleRegenerate } from "@/features/chat/welcome-screen/send-message";
import { makeHandleSummaryGenerate } from "@/features/chat/welcome-screen/summary-generate";
import { makeHandleEditMessage } from "@/features/chat/welcome-screen/edit-message";
import { fetchImageStudioLaunchUrl, isImageStudioSsoOn } from "@/features/image-studio-sso/launch";
import { BUBBLE_COLORS, getModeLabel, getModeIcon, getGridIcon, FEATURE_LIST as BASE_FEATURE_LIST, KNOWLEDGE_BASE_FEATURE, PINNED_MODES, MODE_SAMPLE_PROMPTS, SUGGESTED_PROMPTS } from "@/features/chat/welcome-screen/modes";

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
  // Knowledge Base item: shown only while the backend flag KNOWLEDGE_BASE_ENABLED is on.
  const knowledgeBaseEnabled = useKnowledgeBaseStatus();
  const FEATURE_LIST = knowledgeBaseEnabled ? [...BASE_FEATURE_LIST, KNOWLEDGE_BASE_FEATURE] : BASE_FEATURE_LIST;
  // Image generation is always shown and opens IMAGE_GEN_REDIRECT_URL (backend llm.env / .env) in a new tab.
  const imageGenUrlRef = useRef<string | null>(null);
  // True once the backend has answered, so "no link set" is known rather than "not loaded yet".
  const imageGenCheckedRef = useRef(false);
  // True when the backend offers a one-time Image Studio sign-in link (IMAGE_GEN_SSO_ENABLED).
  const imageStudioSsoRef = useRef(false);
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
      imageStudioSsoRef.current = isImageStudioSsoOn(data);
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
  // The link to open: a fresh Image Studio sign-in link when the backend offers one,
  // otherwise IMAGE_GEN_REDIRECT_URL.
  const resolveImageGenLink = async (): Promise<string | null> => {
    if (!imageGenCheckedRef.current) await loadImageGenUrl();
    if (imageStudioSsoRef.current) {
      const token = await getJWTToken().catch(() => null);
      const signInLink = await fetchImageStudioLaunchUrl(token);
      if (signInLink) return signInLink;
    }
    return imageGenUrlRef.current;
  };
  const openImageGeneration = () => {
    const url = imageGenUrlRef.current;
    if (url && !imageStudioSsoRef.current) {
      window.open(url, "_blank", "noopener,noreferrer");
      return;
    }
    if (imageGenCheckedRef.current && !url && !imageStudioSsoRef.current) {
      notifyNoImageGenLink();
      return;
    }
    // Link not known yet, or a sign-in link must be fetched: open the tab inside the click
    // (pop-up blockers allow it), then point it at the link, or close it if there is none.
    const tab = window.open("about:blank", "_blank");
    void resolveImageGenLink().then((link) => {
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
  const handleCheck = makeHandleCheck({ setSuggestedPromptText, commitDualLLMSelection, setDualLLMResponses, setDualLLMMessage, setMessages, isTemporaryChatEnabled, setIsLoading, messages, selectedMode, detailedAnswer, currentChatId, isSendingMessageRef, setCurrentChatId });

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

  const handleSendMessage = makeHandleSendMessage({ setSuggestedPromptText, toast, isSendingMessageRef, currentChatId, isTemporaryChatEnabled, setCurrentChatId, messages, setMessages, setIsLoading, threadNavEpochRef, selectedMode, detailedAnswer });

  const handleRegenerate = makeHandleRegenerate({ messages, setMessages, handleSendMessage, conversationSessionId });

  // Handle summary generation from dialog

  const handleSummaryGenerate = makeHandleSummaryGenerate({ messages, setMessages, setIsLoading, threadNavEpochRef, selectedMode, detailedAnswer, currentChatId, isSendingMessageRef, setCurrentChatId });

  const handleEditMessage = makeHandleEditMessage({ messages, setMessages, setIsLoading, threadNavEpochRef, selectedMode, detailedAnswer, currentChatId, isSendingMessageRef, setCurrentChatId });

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
