"use client";

import { useRef, useEffect, useLayoutEffect, useState, useCallback, useMemo, Dispatch, SetStateAction } from "react";
import { ChatMessage } from "@/features/chat/ChatMessage";
import { Button } from "@/components/ui/button";
import { RefreshCw, ChevronDown, Lock } from "lucide-react";
import type { ExportMessage } from "@/lib/chat/export-chat";
import { DualLLMResponse } from "@/features/chat/DualLLMResponse";
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from "@/components/ui/tooltip";
import { PptWizardOptions } from "@/features/presentation/types";
declare global {
  interface Window {
    dispatchEvent: (event: Event) => void;
  }
}

type HTMLDivElementWithScroll = HTMLDivElement & {
  scrollTop: number;
  scrollHeight: number;
  clientHeight: number;
  scrollIntoView: (options: { behavior: string; block: string }) => void;
};

interface Record<K extends keyof any, T> {
  [key: string]: T;
}

declare const Date: {
  now: () => number;
  prototype: any;
  new (): any;
  new (value: string | number | any): any;
};

declare const window: Window & typeof globalThis;

export interface Message {
  id: string;
  role: "user" | "assistant";
  content: string;
  /** Backend file ids from /api/upload (for /chat/message `files` / retrieval). */
  attachmentFileIds?: string[];
  /** Parallel to attachmentFileIds — original filenames for content_key. */
  attachmentFileNames?: string[];
  converse_id?: string;
  thinkingSteps?: string[];
  toolCalls?: { tool: string; args: Record<string, unknown>; result?: string }[];
  confidence?: number;
  unverified?: string[];
  followupQuestions?: string[];
  artifacts?: { type: "excel" | "pdf" | "ppt"; filename: string; downloadId: string }[];
  researchPhase?: string;
  pptOptions?: PptWizardOptions;
}

interface ChatAreaProps {
  messages: Message[];
  isLoading?: boolean;
  onRegenerate?: () => void;
  onEditMessage?: (messageId: string, newContent: string) => void;
  onSummaryGenerate?: (hint: string) => void;
  onScrollChange?: (isScrolledDown: boolean) => void;
  /** When user clicks a backend-suggested follow-up question */
  onFollowUpClick?: (question: string) => void;
  /** Chat session title used in export filenames */
  chatTitle?: string;
  /** Dual LLM responses to display */
  dualLLMResponses?: {
    response1: { content: string; model: string; messageId: string } | null;
    response2: { content: string; model: string; messageId: string } | null;
    selected: "response1" | "response2" | null;
  } | null;
  /** Callback when user selects a response */
  onDualLLMSelect?: (selected: "response1" | "response2") => void;
  /** Callback to dismiss dual LLM view */
  onDualLLMDismiss?: () => void;
}

export function ChatArea({ messages, isLoading, onRegenerate, onEditMessage, onSummaryGenerate, onScrollChange, onFollowUpClick, chatTitle, dualLLMResponses, onDualLLMSelect, onDualLLMDismiss }: ChatAreaProps) {
  const scrollContainerRef = useRef<HTMLDivElementWithScroll>(null);
  const bottomRef = useRef<HTMLDivElementWithScroll>(null);
  const [showScrollButton, setShowScrollButton] = useState(false);
  /** Parent header/collapse: hysteresis avoids pt-0 ↔ pt-[180px] thrash near thresholds. */
  const lastScrollStateRef = useRef<boolean>(false);
  const debounceTimeoutRef = useRef<NodeJS.Timeout | null>(null);
  const parentNotifyTimeoutRef = useRef<NodeJS.Timeout | null>(null);
  const layoutCheckTimeoutRef = useRef<NodeJS.Timeout | null>(null);
  /**
   * Cooldown timestamp (ms) until which we refuse to notify the parent of a new
   * isScrolledDown value. Header/main transitions last ~300ms and changing them
   * themselves mutates clientHeight / overflow, which can feed back into this
   * check. Without this cooldown the header visibly toggles open/close/open.
   */
  const notifyCooldownUntilRef = useRef<number>(0);

  const scrollContainerToBottom = useCallback(() => {
    const container = scrollContainerRef.current;
    if (!container) return;
    // Instant scroll inside the chat pane only — avoids window scroll + smooth-scroll oscillation
    container.scrollTop = container.scrollHeight;
  }, []);

  /** User clicked "scroll down" — smooth is fine (single action). */
  const scrollToBottomSmooth = useCallback(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, []);

  /** Notify parent while respecting a cooldown so header/padding transitions don't feed back. */
  const notifyScrollState = useCallback(
    (next: boolean) => {
      const now = Date.now();
      if (now < notifyCooldownUntilRef.current) {
        return;
      }
      notifyCooldownUntilRef.current = now + 450;
      onScrollChange?.(next);
    },
    [onScrollChange]
  );

  // Check scroll position and notify parent
  const checkScrollPosition = useCallback(() => {
    const container = scrollContainerRef.current;
    if (!container) return;

    // Some overflow slop so borderline content does not toggle hasOverflow every re-layout.
    const hasOverflow = container.scrollHeight > container.clientHeight + 4;

    if (!hasOverflow) {
      // Only roll back to "header visible" if we are clearly near the top — otherwise
      // transient measurements during streaming / transitions would open the header.
      if (lastScrollStateRef.current !== false && container.scrollTop <= 16) {
        lastScrollStateRef.current = false;
        notifyScrollState(false);
      }
      setShowScrollButton(false);
      return;
    }

    const isNearBottom = container.scrollHeight - container.scrollTop - container.clientHeight < 100;
    setShowScrollButton(!isNearBottom);

    const st = container.scrollTop;
    const prev = lastScrollStateRef.current;
    // Wider hysteresis: only collapse the header once the user is clearly scrolled in,
    // and only re-open when they are almost back at the top.
    const isScrolledDown: boolean = prev ? st > 16 : st > 120;

    if (lastScrollStateRef.current !== isScrolledDown) {
      lastScrollStateRef.current = isScrolledDown;
      if (parentNotifyTimeoutRef.current) {
        clearTimeout(parentNotifyTimeoutRef.current);
      }
      parentNotifyTimeoutRef.current = setTimeout(() => {
        parentNotifyTimeoutRef.current = null;
        notifyScrollState(isScrolledDown);
      }, 120);
    }
  }, [notifyScrollState]);

  // Track scroll position to show/hide scroll button and notify parent about scroll state
  const handleScroll = useCallback((e: React.UIEvent<HTMLDivElement>) => {
    // Debounce scroll events to prevent rapid state changes
    if (debounceTimeoutRef.current) {
      clearTimeout(debounceTimeoutRef.current);
    }

    debounceTimeoutRef.current = setTimeout(() => {
      checkScrollPosition();
    }, 50); // 50ms debounce
  }, [checkScrollPosition]);

  // Sync scroll after DOM updates (streaming tokens) — instant scrollTop avoids smooth-scroll fights.
  // Deferred checkScrollPosition lets follow-ups / collapsibles finish layout before we notify parent.
  useLayoutEffect(() => {
    if ((messages as any).length === 0) {
      lastScrollStateRef.current = false;
      notifyCooldownUntilRef.current = 0;
      onScrollChange?.(false);
      setShowScrollButton(false);
      return;
    }

    scrollContainerToBottom();

    if (layoutCheckTimeoutRef.current) {
      clearTimeout(layoutCheckTimeoutRef.current);
    }
    layoutCheckTimeoutRef.current = setTimeout(() => {
      layoutCheckTimeoutRef.current = null;
      checkScrollPosition();
    }, 120);

    return () => {
      if (layoutCheckTimeoutRef.current) {
        clearTimeout(layoutCheckTimeoutRef.current);
        layoutCheckTimeoutRef.current = null;
      }
    };
  }, [messages, isLoading, scrollContainerToBottom, checkScrollPosition, onScrollChange]);

  // Cleanup debounce timeout on unmount
  useEffect(() => {
    return () => {
      if (debounceTimeoutRef.current) {
        clearTimeout(debounceTimeoutRef.current);
      }
      if (parentNotifyTimeoutRef.current) {
        clearTimeout(parentNotifyTimeoutRef.current);
      }
      if (layoutCheckTimeoutRef.current) {
        clearTimeout(layoutCheckTimeoutRef.current);
      }
    };
  }, []);

  return (
    <div className="flex flex-col h-full relative min-h-0 min-w-0">
      {/* Dual LLM Response View */}
      {dualLLMResponses?.response1 && dualLLMResponses?.response2 && (
        <div className="flex-1 overflow-y-auto overflow-x-hidden px-3 sm:px-5 py-4 pb-[var(--composer-offset,12rem)]">
          <DualLLMResponse
            response1={{
              ...dualLLMResponses.response1,
              content: (messages as any).find(m => m.id === dualLLMResponses.response1.messageId)?.content || dualLLMResponses.response1.content
            }}
            response2={{
              ...dualLLMResponses.response2,
              content: (messages as any).find(m => m.id === dualLLMResponses.response2.messageId)?.content || dualLLMResponses.response2.content
            }}
            selected={dualLLMResponses.selected}
            onAccept={onDualLLMSelect || (() => {})}
            onDismiss={onDualLLMDismiss || (() => {})}
          />
        </div>
      )}

      <div
        ref={scrollContainerRef}
        className={`flex-1 overflow-y-auto overflow-x-hidden px-3 sm:px-5 pb-[var(--composer-offset,12rem)] ${dualLLMResponses?.response1 && dualLLMResponses?.response2 ? "hidden" : ""}`}
        onScroll={handleScroll}
      >
        <div className="w-full max-w-6xl mx-auto py-3 px-0 sm:px-1">
          {(messages as any).map((message, index) => (
            <ChatMessage
              key={message.converse_id || message?.id }
              role={message.role}
              content={message.content}
              attachmentFileNames={message.attachmentFileNames}
              messageId={message.id}
              onEdit={onEditMessage}
              isLoading={isLoading && message.role === "assistant" && index === (messages as any).length - 1}
              onSummaryGenerate={onSummaryGenerate}
              onRegenerate={onRegenerate && message.role === "assistant" && index === (messages as any).length - 1 && !isLoading ? onRegenerate : undefined}
              thinkingSteps={message.thinkingSteps}
              toolCalls={message.toolCalls}
              researchPhase={message.researchPhase}
              followupQuestions={message.followupQuestions}
              onFollowUpClick={onFollowUpClick}
              artifacts={message.artifacts}
              chatTitle={chatTitle}
              allMessages={(messages as any).map(m => ({ role: m.role, content: m.content } as ExportMessage))}
            />
          ))}

          <div ref={bottomRef} />
        </div>
      </div>

      {/* Scroll to bottom button */}
      {showScrollButton && (
        <Button
          onClick={scrollToBottomSmooth}
          className="absolute bottom-[calc(var(--composer-offset,12rem)+0.5rem)] right-4 md:right-8 rounded-full shadow-lg bg-card text-foreground hover:bg-muted hover:text-foreground animate-fade-in z-30"
          >
 
          <ChevronDown className="h-5 w-5" />
        </Button>
      )}
    </div>
  );
}
