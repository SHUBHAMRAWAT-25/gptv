"use client";

import { useState, useMemo, useEffect, useRef } from "react";
import Image from "next/image";
import { Copy, Edit2, Check, Code, RefreshCw, Loader2, ChevronRight, Wrench, Link2, MessageSquare, FileSpreadsheet, FileDown, Presentation, FileText, FileImage, Download, Settings2, File, ThumbsUp, ThumbsDown } from "lucide-react";
import { SpeechPlayer } from "@/components/SpeechPlayer";
import { EmailShareButton } from "@/components/EmailShareButton";
import { getLoginIdSync } from "@/lib/api/api-client-helpers";
import { useSpeech } from "@/hooks/useSpeech";
import { useTheme } from "next-themes";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuSeparator, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { parseCommand, removeCommandFromContent, ParsedCommand } from "@/lib/chat/command-parser";
import { prepareAssistantDisplay, parseUserMessageAttachment } from "@/lib/chat/chat-display";
import { downloadChatArtifact, getJWTToken } from "@/lib/api/api-client";
import { useToast } from "@/hooks/use-toast";
import { SummaryDialog } from "@/features/chat/SummaryDialog";
import { PdfIconButton } from "@/features/pdf/PdfIconButton";
import { generateSmartFilename } from "@/lib/filename-generator";
import ReactMarkdown from "react-markdown";
import { PdfViewerSplitView } from "@/features/pdf/PdfViewerSplitView";
import remarkGfm from "remark-gfm";
import { Prism as SyntaxHighlighter } from "react-syntax-highlighter";
import { vscDarkPlus, vs } from "react-syntax-highlighter/dist/esm/styles/prism";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import { exportChat, type ExportFormat, type ExportMessage } from "@/lib/chat/export-chat";
import {
  computeFeedbackKey,
  getFeedback,
  saveFeedback,
  type FeedbackValue,
} from "@/lib/chat/feedback-storage";

const LOADING_PHRASES = [
  "Thinking…",
  "Working on your request…",
  "Gathering context…",
  "Cooking up an answer…",
  "Generating…",
  "Polishing the response…",
  "Almost there…",
  "Still on it…",
];

function useRotatingPhrase(active: boolean, intervalMs = 2800) {
  const [index, setIndex] = useState(0);
  useEffect(() => {
    if (!active) return;
    const id = setInterval(
      () => setIndex((i) => (i + 1) % LOADING_PHRASES.length),
      intervalMs
    );
    return () => clearInterval(id);
  }, [active, intervalMs]);
  useEffect(() => {
    if (!active) setIndex(0);
  }, [active]);
  return active ? LOADING_PHRASES[index] : "";
}

interface ChatMessageProps {
  role: "user" | "assistant";
  content: string;
  /** When set, drives attachment chips for user messages (from upload). */
  attachmentFileNames?: string[];
  messageId: string;
  onEdit?: (messageId: string, newContent: string) => void;
  isLoading?: boolean;
  onSummaryGenerate?: (hint: string) => void;
  onRegenerate?: () => void;
  thinkingSteps?: string[];
  toolCalls?: { tool: string; args: Record<string, unknown>; result?: string }[];
  researchPhase?: string;
  /** Suggested questions from backend SSE (`followup` event); shown as clickable chips when `onFollowUpClick` is set. */
  followupQuestions?: string[];
  onFollowUpClick?: (question: string) => void;
  /** Excel/PDF downloads from backend (`artifact` SSE events). */
  artifacts?: {
    type: "excel" | "pdf" | "ppt";
    filename: string;
    downloadId: string;
  }[];
  /** For export: title of the chat session */
  chatTitle?: string;
  /** For "Export full conversation" — all messages in the thread */
  allMessages?: ExportMessage[];
  /** Current chat/conversation id — used to build a stable feedback key. */
  chatId?: string | null;
}

function attachmentIconForFilename(name: string) {
  const ext = name.split(".").pop()?.toLowerCase() ?? "";
  const imageLike = ["png", "jpg", "jpeg", "webp", "gif", "bmp", "svg", "tif", "tiff", "heic"].includes(ext);
  if (imageLike) {
    return <FileImage className="h-3.5 w-3.5 shrink-0 text-sky-600 dark:text-sky-400" aria-hidden />;
  }
  return <FileText className="h-3.5 w-3.5 shrink-0 text-muted-foreground" aria-hidden />;
}

/**
 * Check if the assistant's response contains PDF content or was generated in response to a PDF request
 */
function shouldShowPdfButton(assistantContent: string, userContent?: string): boolean {
  if (!assistantContent) return false;

  const lowerContent = assistantContent.toLowerCase();
  const lowerUserContent = userContent?.toLowerCase() || '';

  // Check if the response contains PDF markers or PDF-related content
  const pdfIndicators = [
    '[pdf_start]', '[pdf_end]', 'pdf_filename:', 'document.pdf',
    'pdf document', 'pdf report', 'pdf summary'
  ];

  // Check if the response contains diagram-related content
  const diagramIndicators = [
    'flow diagram', 'flowchart', 'sequence diagram', 'diagram',
    'visualization', 'mermaid', 'plantuml'
  ];

  // Check if user requested PDF generation
  const userPdfIndicators = [
    'generate pdf', 'create pdf', 'make pdf', 'pdf of',
    'export to pdf', 'convert to pdf', 'as pdf',
    'generate pdf on', 'make pdf of', 'create pdf from',
    'pdf please', 'give me pdf', 'show pdf', 'create pdf',
    'make pdf', 'generate pdf', 'export pdf', 'convert pdf',
    'as pdf', 'to pdf', 'in pdf', 'as a pdf', 'to a pdf',
    'in a pdf', 'pdf version', 'pdf format', 'pdf document'
  ];

  // Check if any indicator is present
  const hasPdfMarkers = pdfIndicators.some(indicator =>
    lowerContent.includes(indicator)
  );
  const hasDiagramIndicators = diagramIndicators.some(indicator =>
    lowerContent.includes(indicator)
  );
  const userRequestedPdf = userPdfIndicators.some(indicator =>
    lowerUserContent.includes(indicator)
  );

  // Show button if response has PDF markers/diagrams OR user explicitly requested PDF
  return hasPdfMarkers || hasDiagramIndicators || userRequestedPdf;
}


export function ChatMessage({
  role,
  content,
  attachmentFileNames,
  messageId,
  onEdit,
  isLoading = false,
  onSummaryGenerate,
  onRegenerate,
  thinkingSteps,
  toolCalls,
  researchPhase,
  followupQuestions,
  onFollowUpClick,
  artifacts,
  chatTitle,
  allMessages,
  chatId,
}: ChatMessageProps) {
  const { theme } = useTheme();
  const { toast } = useToast();
  const [mounted, setMounted] = useState(false);
  const isUser = role === "user";
  const [isEditing, setIsEditing] = useState(false);
  const [editedContent, setEditedContent] = useState("");
  const [copied, setCopied] = useState(false);
  const [copiedCodeIndex, setCopiedCodeIndex] = useState<string | null>(null);
  const [isExporting, setIsExporting] = useState(false);
  const [parsedCommand, setParsedCommand] = useState<ParsedCommand | null>(null);
  const [showSummaryDialog, setShowSummaryDialog] = useState(false);
  /** Reasoning / tools panel: closed by default; user opens to inspect */
  const [reasoningOpen, setReasoningOpen] = useState(false);
  /** Citations extracted from [SOURCE:...] — closed by default */
  const [sourcesOpen, setSourcesOpen] = useState(false);
  /** PDF viewer dialog state */
  const [pdfViewerOpen, setPdfViewerOpen] = useState(false);
  const [currentPdfData, setCurrentPdfData] = useState<{
    url: string;
    filename: string;
    downloadId: string;
    content: string;
  } | null>(null);
  /** Feedback state - tracks if user has given positive/negative feedback */
  const [feedbackGiven, setFeedbackGiven] = useState<"positive" | "negative" | null>(null);
  /** Feedback modal state */
  const [feedbackModalOpen, setFeedbackModalOpen] = useState(false);
  const [feedbackType, setFeedbackType] = useState<"positive" | "negative" | null>(null);
  const [feedbackComment, setFeedbackComment] = useState("");
  const [isSubmittingFeedback, setIsSubmittingFeedback] = useState(false);
  const loadingPhrase = useRotatingPhrase(!isUser && isLoading);

  /**
   * Stable feedback key (chat id + role + content). Unlike `messageId`, this
   * does not change between the live view and a reloaded chat, so the submitted
   * highlight can be restored after refresh / reopen (see lib/feedback-storage).
   */
  const feedbackKey = useMemo(
    () => (isUser ? null : computeFeedbackKey(chatId, role, content)),
    [isUser, chatId, role, content]
  );

  // Restore the persisted feedback highlight after refresh / chat reopen.
  // Only for completed assistant messages (not while streaming).
  useEffect(() => {
    if (isUser || !feedbackKey) return;
    // Restore feedback whenever the feedbackKey changes
    // This handles both initial mount and content updates
    // We don't check isLoading here because feedback should persist even during streaming
    const stored = getFeedback(feedbackKey);
    if (stored) {
      setFeedbackGiven(stored);
    }
  }, [feedbackKey, isUser]);
  const codeBlockCounterRef = useRef(0);
  const codeBlockDataRef = useRef<Map<string, { language: string; code: string }>>(new Map());

  const hasReasoningPanel =
    (thinkingSteps && thinkingSteps.length > 0) ||
    (toolCalls && toolCalls.length > 0) ||
    !!researchPhase?.trim();

  const followups = useMemo(
    () => (followupQuestions ?? []).map((q) => q.trim()).filter(Boolean),
    [followupQuestions]
  );

  const userParsed = useMemo(() => {
    try {
      const result = parseUserMessageAttachment(content, attachmentFileNames);
      // Ensure we always return valid strings
      return {
        text: String(result.text || ''),
        attachmentNames: Array.isArray(result.attachmentNames)
          ? result.attachmentNames.map(name => String(name))
          : []
      };
    } catch (error) {
      console.error('Error parsing user message:', error);
      return {
        text: String(content || ''),
        attachmentNames: []
      };
    }
  }, [content, attachmentFileNames]);

  useEffect(() => {
    if (isUser && !isEditing) {
      setEditedContent(userParsed.text);
    }
  }, [isUser, isEditing, userParsed.text]);

  useEffect(() => {
    setMounted(true);
  }, []);

  // Detect and parse command patterns in assistant messages
  useEffect(() => {
    if (!isUser && content) {
      const command = parseCommand(content);
      if (command) {
        setParsedCommand(command);
        // Auto-open dialog when command is detected
        setShowSummaryDialog(true);
      } else {
        setParsedCommand(null);
      }
    }
  }, [content, isUser]);

  // Handle summary generation
  const handleSummaryGenerate = (hint: string) => {
    if (onSummaryGenerate) {
      onSummaryGenerate(hint);
    }
  };

  // Strip legacy ReAct trace, SOURCE tags, fix markdown; then remove NSEGPT command markup
  const { displayMarkdown, sourceTags } = useMemo(() => {
    if (isUser) return { displayMarkdown: content, sourceTags: [] as string[] };
    const prep = prepareAssistantDisplay(content);
    let md = prep.body;
    if (parsedCommand) md = removeCommandFromContent(md);
    return { displayMarkdown: md, sourceTags: prep.sources };
  }, [content, isUser, parsedCommand]);

  /** Hide the response bubble + action row until the assistant actually has content to show. */
  const hasContent = displayMarkdown.trim().length > 0;

  // Check if the content already contains thought/action markers that are being shown inline
  const contentHasThoughtAction = displayMarkdown.includes('Thought:') || displayMarkdown.includes('Action:');

  // Create a rendered HTML version of markdown for PDF viewer
  const renderedMarkdownContent = useMemo(() => {
    if (!displayMarkdown) return '';

    // First, strip all markdown syntax
    let cleanContent = displayMarkdown;

    // Remove code blocks (including the content inside)
    cleanContent = cleanContent.replace(/```[\s\S]*?```/g, '');

    // Remove inline code
    cleanContent = cleanContent.replace(/`[^`]+`/g, (match) => {
      return match.replace(/`/g, '');
    });

    // Remove heading markers
    cleanContent = cleanContent.replace(/^#+\s*/gm, '');

    // Remove bold/italic markers
    cleanContent = cleanContent.replace(/\*\*(.*?)\*\*/g, '$1');
    cleanContent = cleanContent.replace(/\*(.*?)\*/g, '$1');
    cleanContent = cleanContent.replace(/_(.*?)_/g, '$1');

    // Remove list markers
    cleanContent = cleanContent.replace(/^\s*[-*+]\s*/gm, '');
    cleanContent = cleanContent.replace(/^\s*\d+\.\s*/gm, '');
    cleanContent = cleanContent.replace(/^\s*[IVX]+[\.)]\s*/gm, '');

    // Remove horizontal rules
    cleanContent = cleanContent.replace(/^\s*[-*_]{3,}\s*$/gm, '');

    // Remove table markdown - replace pipes with spaces and remove alignment lines
    cleanContent = cleanContent.replace(/\|/g, ' | ');
    cleanContent = cleanContent.replace(/^[-:|]+\s*$/gm, '');
    // Also remove any remaining pipes that might be in table content
    cleanContent = cleanContent.replace(/\|/g, ' ');

    // Remove empty lines and normalize whitespace
    cleanContent = cleanContent.replace(/\n{3,}/g, '\n\n');
    cleanContent = cleanContent.replace(/\n/g, '\n');

    // Replace multiple spaces with single space
    cleanContent = cleanContent.replace(/\s+/g, ' ');

    return cleanContent.trim();
  }, [displayMarkdown]);

  const handleCopy = async () => {
    await navigator.clipboard.writeText(content);
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  };

  const handleExport = async (format: ExportFormat, scope: "single" | "conversation") => {
    if (isExporting) return;
    setIsExporting(true);
    try {
      const messages: ExportMessage[] =
        scope === "conversation" && allMessages?.length
          ? allMessages
          : [{ role, content }];
      await exportChat({ format, messages, chatTitle, timestamp: new Date() });
      toast({
        title: "Export successful",
        description: `Downloaded as ${(format as string).toUpperCase()}.`,
      });
    } catch (e) {
      toast({
        title: "Export failed",
        description: e instanceof Error ? e.message : "Please try again.",
        variant: "destructive",
      });
    } finally {
      setIsExporting(false);
    }
  };

  const handleCopyCode = async (code: string, codeId: string) => {
    await navigator.clipboard.writeText(code);
    setCopiedCodeIndex(codeId);
    setTimeout(() => setCopiedCodeIndex(null), 2000);
  };

  // Handle feedback submission - opens modal for detailed feedback
  const handleFeedback = (feedbackType: "positive" | "negative") => {
    setFeedbackType(feedbackType);
    setFeedbackComment("");
    setFeedbackModalOpen(true);
  };

  // Handle detailed feedback submission
  const handleSubmitFeedback = async () => {
    if (!feedbackType) return;

    setIsSubmittingFeedback(true);
    try {
      // Create feedback data structure
      const username = getLoginIdSync();
      const feedbackData = {
        review: feedbackType,
        feedbackDetails: feedbackComment || "",
        username: username || "anonymous",
        message_id: messageId,
      };

      // Obtain a server-signed JWT so the request passes the requireJWT gate
      const token = await getJWTToken();
      const headers: Record<string, string> = {
        'Content-Type': 'application/json',
      };
      if (token) {
        headers['Authorization'] = `Bearer ${token}`;
      }

      // Call the backend API to submit feedback
      const response = await fetch('/api/feedback', {
        method: 'POST',
        headers,
        body: JSON.stringify(feedbackData),
      });

      if (!response.ok) {
        throw new Error('Failed to submit feedback');
      }

      const result = await response.json();

      // Show toast notification
      toast({
        title: "Feedback submitted",
        description: `Thank you for your ${feedbackType === "positive" ? "positive" : "negative"} feedback!`,
        variant: "default",
      });

      // Update the feedback state
      setFeedbackGiven(feedbackType);

      // Persist the choice so the highlight survives refresh / chat reopen.
      if (feedbackKey) {
        saveFeedback(feedbackKey, feedbackType as FeedbackValue);
      }

      // Close the modal
      setFeedbackModalOpen(false);
    } catch (error) {
      toast({
        title: "Feedback error",
        description: "Failed to submit feedback. Please try again.",
        variant: "destructive",
      });
    } finally {
      setIsSubmittingFeedback(false);
    }
  };

  // Handle cancel feedback
  const handleCancelFeedback = () => {
    setFeedbackModalOpen(false);
    setFeedbackComment("");
  };

  // Reset code block counter and data when content changes
  useEffect(() => {
    codeBlockCounterRef.current = 0;
    codeBlockDataRef.current.clear();
  }, [displayMarkdown]);

  // Custom components for react-markdown
  const markdownComponents = useMemo(() => {
    const syntaxTheme = mounted && theme === "dark" ? vscDarkPlus : vs;
    
    return {
    // Pre element for code blocks
    pre: ({ node, children, ...props }: any) => {
      // Check if children is a code element with language class
      const codeElement = Array.isArray(children) ? children[0] : children;
      const codeProps = codeElement?.props || {};
      const className = codeProps.className || '';
      const match = /language-(\w+)/.exec(className);
      
      if (match && !codeProps.inline) {
        const language = match[1];
        const codeString = String(codeProps.children || '').replace(/\n$/, '');
        const codeId = `${messageId}-code-${codeBlockCounterRef.current++}`;
        
        // Store code block data
        codeBlockDataRef.current.set(codeId, { language, code: codeString });
        
        return (
          <div key={codeId} className="relative group/code my-4">
            <div className="bg-muted border border-border rounded-lg overflow-hidden">
              {language && (
                <div className="px-4 py-2 bg-muted/50 border-b border-border text-xs text-muted-foreground font-mono">
                  {language}
                </div>
              )}
              <SyntaxHighlighter
                language={language}
                style={syntaxTheme}
                wrapLongLines
                customStyle={{
                  margin: 0,
                  padding: '1rem',
                  background: 'transparent',
                  fontSize: '0.875rem',
                  overflowX: 'auto',
                  maxWidth: '100%',
                }}
                PreTag="div"
                {...props}
              >
                {codeString}
              </SyntaxHighlighter>
            </div>
            <Button
              variant="ghost"
              size="icon"
              className="absolute top-2 right-2 h-7 w-7 opacity-0 group-hover/code:opacity-100 transition-opacity active:bg-purple-600"
              onClick={() => handleCopyCode(codeString, codeId)}
              title="Copy code"
            >
              {copiedCodeIndex === codeId ? (
                <Check className="h-3.5 w-3.5 text-green-500" />
              ) : (
                <Code className="h-3.5 w-3.5" />
              )}
            </Button>
          </div>
        );
      }
      // Regular pre element
      return <pre className="my-4 overflow-x-auto" {...props}>{children}</pre>;
    },
    // Code element
    code: ({ node, inline, className, children, ...props }: any) => {
      // Inline code
      if (inline) {
        return (
          <code
            className="inline rounded bg-muted px-1.5 py-0.5 align-baseline text-[0.9em] font-mono [overflow-wrap:break-word] [word-break:normal]"
            {...props}
          >
            {children}
          </code>
        );
      }
      // Block code (will be wrapped by pre)
      return (
        <code className={`text-sm font-mono block ${className || ''}`} {...props}>
          {children}
        </code>
      );
    },
    // Headers
    h1: ({ node, ...props }: any) => (
      <h1 className="text-2xl font-bold text-foreground mt-6 mb-4" {...props} />
    ),
    h2: ({ node, ...props }: any) => (
      <h2 className="text-xl font-bold text-foreground mt-5 mb-3" {...props} />
    ),
    h3: ({ node, ...props }: any) => (
      <h3 className="text-lg font-bold text-foreground mt-4 mb-2" {...props} />
    ),
    h4: ({ node, ...props }: any) => (
      <h4 className="text-base font-semibold text-foreground mt-3 mb-2" {...props} />
    ),
    h5: ({ node, ...props }: any) => (
      <h5 className="text-sm font-semibold text-foreground mt-3 mb-1.5" {...props} />
    ),
    h6: ({ node, ...props }: any) => (
      <h6 className="text-sm font-medium text-foreground/90 mt-2 mb-1.5" {...props} />
    ),
    // Paragraphs
    p: ({ node, ...props }: any) => (
      <p className="mb-4 last:mb-0" {...props} />
    ),
    // Lists — list-outside + padding matches ChatGPT-style alignment (list-inside fragments bullets vs body)
    ul: ({ node, ...props }: any) => (
      <ul
        className="mb-4 list-disc list-outside pl-6 space-y-2 marker:text-foreground [&_ul]:mt-2 [&_ol]:mt-2"
        {...props}
      />
    ),
    ol: ({ node, ...props }: any) => (
      <ol
        className="mb-4 list-decimal list-outside pl-6 space-y-2 marker:text-foreground [&_ul]:mt-2 [&_ol]:mt-2"
        {...props}
      />
    ),
    li: ({ node, ...props }: any) => (
      <li
        className="leading-relaxed [&>p]:mb-2 [&>p]:last:mb-0 [&>p:first-child]:mt-0 [&>input[type=checkbox]]:mr-2 [&>input[type=checkbox]]:align-middle"
        {...props}
      />
    ),
    // Links — break long URLs instead of overflowing the bubble on narrow viewports
    a: ({ node, ...props }: any) => (
      <a
        className="break-words text-primary underline-offset-2 hover:underline"
        target="_blank"
        rel="noopener noreferrer"
        {...props}
      />
    ),
    // Images (GFM / HTML) — prevent wide images from breaking layout
    img: ({ node, ...props }: any) => (
      // eslint-disable-next-line @next/next/no-img-element -- remote chat images; domains not known at build time
      <img
        className="my-3 max-h-[min(70vh,560px)] w-auto max-w-full rounded-md border border-border object-contain"
        loading="lazy"
        {...props}
      />
    ),
    // Blockquotes
    blockquote: ({ node, ...props }: any) => (
      <blockquote className="border-l-4 border-border pl-4 italic my-4 text-muted-foreground" {...props} />
    ),
    // Horizontal rule
    hr: ({ node, ...props }: any) => (
      <hr className="my-4 border-border" {...props} />
    ),
    // Tables
    table: ({ node, ...props }: any) => (
      <div className="overflow-x-auto my-4 max-w-full">
        <table className="w-full min-w-[28rem] border-collapse border border-border" {...props} />
      </div>
    ),
    thead: ({ node, ...props }: any) => (
      <thead className="bg-muted" {...props} />
    ),
    tbody: ({ node, ...props }: any) => (
      <tbody {...props} />
    ),
    tr: ({ node, ...props }: any) => (
      <tr className="border-b border-border" {...props} />
    ),
    th: ({ node, ...props }: any) => (
      <th className="border border-border px-2 sm:px-4 py-2 text-left font-semibold break-words align-top" {...props} />
    ),
    td: ({ node, ...props }: any) => (
      <td className="border border-border px-2 sm:px-4 py-2 break-words align-top" {...props} />
    ),
  };
  }, [messageId, copiedCodeIndex, mounted, theme, displayMarkdown]);

  const handleEdit = () => {
    if (isUser && onEdit) {
      setEditedContent(userParsed.text);
      setIsEditing(true);
    }
  };

  const handleSaveEdit = () => {
    if (!onEdit) return;
    const hasAttachments = userParsed.attachmentNames.length > 0;
    if (!editedContent.trim() && !hasAttachments) return;
    const suffix = hasAttachments
      ? `\n[Attached: ${userParsed.attachmentNames.join(", ")}]`
      : "";
    onEdit(messageId, editedContent.trim() + suffix);
    setIsEditing(false);
  };

  const handleCancelEdit = () => {
    setEditedContent(userParsed.text);
    setIsEditing(false);
  };

  return (
    <div
      className={cn(
        "flex gap-3 sm:gap-4 py-4 group w-full min-w-0",
        isUser ? "justify-start" : "justify-start"
      )}
    >
      <div className="flex-shrink-0 w-8 h-8 rounded-full flex items-center justify-center">
        {isUser ? (
          <div className="w-8 h-8 rounded-full bg-primary flex items-center justify-center text-primary-foreground text-sm font-semibold">
            {(getLoginIdSync() || "U").charAt(0).toUpperCase()}
          </div>
        ) : (
          <div className="relative w-8 h-8 flex items-center justify-center">
            <Image
              src="/images/NSELogoOnly.png"
              alt="NSE Logo"
              width={32}
              height={32}
              className={cn("object-contain w-full h-full transition-opacity", isLoading && "opacity-85")}
            />
          </div>
        )}
      </div>
      <div className={cn("space-y-2 min-w-0 flex-1", isUser ? "w-full" : "w-full")}>
        {isUser ? (
          <div className="relative w-full">
            <div className="bg-card border border-border rounded-xl px-3 sm:px-4 py-3 w-full max-w-full text-left min-w-0">
              {isEditing ? (
                <div className="space-y-2">
                  <textarea
                    value={editedContent}
                    onChange={(e) => setEditedContent(e.target.value)}
                    className="w-full bg-transparent border border-border rounded-md px-2 py-1 text-foreground resize-none focus:outline-none focus:ring-2 focus:ring-primary"
                    rows={3}
                    autoFocus
                  />
                  <div className="flex gap-2">
                    <Button
                      size="sm"
                      variant="default"
                      onClick={handleSaveEdit}
                      className="h-7 text-xs"
                    >
                      <Check className="h-3 w-3 mr-1" />
                      Save
                    </Button>
                    <Button
                      size="sm"
                      variant="outline"
                      onClick={handleCancelEdit}
                      className="h-7 text-xs"
                    >
                      Cancel
                    </Button>
                  </div>
                </div>
              ) : (
                <div className="space-y-2 pr-12 sm:pr-14 min-w-0">
                  {userParsed.text ? (
                    <p className="text-foreground whitespace-pre-wrap break-words">
                      {userParsed.text}
                    </p>
                  ) : null}
                  {userParsed.attachmentNames.length > 0 && (
                    <div
                      className="flex flex-wrap gap-2"
                      role="list"
                      aria-label="Attachments"
                    >
                      {userParsed.attachmentNames.map((name, i) => (
                        <div
                          key={`${messageId}-att-${i}-${name}`}
                          role="listitem"
                          className={cn(
                            "inline-flex max-w-full items-center gap-2 rounded-lg border border-border/80 bg-muted/40 px-2.5 py-1.5 text-xs font-medium text-foreground",
                            "shadow-sm"
                          )}
                        >
                          {attachmentIconForFilename(name)}
                          <span className="truncate" title={name}>
                            {name}
                          </span>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              )}
            </div>
            {!isEditing && (
              <div className="absolute top-2 right-2 flex gap-1">
                <Button
                   variant="ghost"
                   size="icon"
                   className="h-7 w-7 bg-muted hover:bg-muted/80 active:bg-purple-600 text-foreground rounded-full transition-colors"
                   onClick={handleEdit}
                   title="Edit"
                 >
                  <Edit2 className="h-3.5 w-3.5" />
                </Button>
                <Button
                   variant="ghost"
                   size="icon"
                   className="h-7 w-7 bg-muted hover:bg-muted/80 active:bg-purple-600 text-foreground rounded-full transition-colors"
                   onClick={handleCopy}
                   title="Copy"
                 >
                    {copied ? (
                      <Check className="h-3.5 w-3.5 text-green-500" />
                    ) : (
                      <Copy className="h-3.5 w-3.5" />
                    )}
                  </Button>
                </div>
            )}
          </div>
        ) : (
          <div className="relative w-full max-w-full min-w-0 group space-y-3">
            {isLoading && (
              <div
                className="flex items-center gap-2.5 rounded-lg border border-primary/20 bg-primary/5 px-3 py-2 text-sm text-muted-foreground"
                aria-live="polite"
              >
                <Loader2 className="h-4 w-4 shrink-0 animate-spin text-primary" />
                <span className="transition-opacity duration-300">{loadingPhrase}</span>
              </div>
            )}

            {artifacts && (artifacts as any).length > 0 && (
              <div className="flex flex-col gap-2 w-full max-w-full">
                <p className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                  Downloads
                </p>
                <div className="flex flex-wrap gap-2">
                  {(artifacts as any).map((a: any, i: number) => (
                    <button
                      key={`${messageId}-art-${a.downloadId}-${i}`}
                      type="button"
                      onClick={async () => {
                        try {
                          if (a.type === "pdf") {
                            // For PDFs, show preview instead of just downloading
                            const url = await downloadChatArtifact(a.downloadId, a.filename, true);
                            setCurrentPdfData({
                              url: url as string,
                              filename: a.filename,
                              downloadId: a.downloadId,
                              content: renderedMarkdownContent,
                            });
                            setPdfViewerOpen(true);
                          } else {
                            // For other file types, just download
                            await downloadChatArtifact(a.downloadId, a.filename);
                          }
                        } catch (e) {
                          const msg = (e as any) instanceof Error ? (e as Error).message : "Download failed";
                          toast({
                            variant: "destructive",
                            title: "Could not download file",
                            description: msg,
                          });
                        }
                      }}
                      className={cn(
                        "inline-flex items-center gap-2 rounded-lg border border-border bg-muted/40 px-3 py-2 text-sm font-medium text-foreground text-left",
                        "hover:bg-muted/70 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                      )}
                    >
                      {(() => {
                        const isExcel = a.type === "excel" || (a.filename as string).toLowerCase().endsWith('.xlsx') || (a.filename as string).toLowerCase().endsWith('.xls');
                        const isPpt = a.type === "ppt" || (a.filename as string).toLowerCase().endsWith('.pptx') || (a.filename as string).toLowerCase().endsWith('.ppt');
                        return isExcel ? (
                          <FileSpreadsheet className="h-4 w-4 shrink-0 text-emerald-600" aria-hidden />
                        ) : isPpt ? (
                          <Presentation className="h-4 w-4 shrink-0 text-amber-600" aria-hidden />
                        ) : (
                          <File className="h-4 w-4 shrink-0 text-yellow-500" aria-hidden />
                        );
                      })()}
                      <span className="truncate max-w-[min(100%,280px)]">{a.filename}</span>
                      <span className="text-xs text-muted-foreground">
                        ({a.type === "excel" || (a.filename as string).toLowerCase().endsWith('.xlsx') || (a.filename as string).toLowerCase().endsWith('.xls') ? "Excel" : a.type === "ppt" || (a.filename as string).toLowerCase().endsWith('.pptx') || (a.filename as string).toLowerCase().endsWith('.ppt') ? "PowerPoint" : "PDF"})
                      </span>
                    </button>
                  ))}
                </div>
              </div>
            )}

          <div
              className={cn(
                "chat-markdown border border-border text-foreground leading-relaxed w-full max-w-full min-w-0 overflow-x-auto chat-message-bg",
                isLoading && !hasContent
                  ? "rounded-lg px-3 py-2 text-sm"
                  : "rounded-xl px-3 sm:px-4 py-3 text-[15px] sm:text-base"
              )}
              style={{
                backgroundColor: mounted && theme === "dark" ? "hsl(240 10% 6%)" : "#FFF"
              }}
            >
              {isLoading && !hasContent ? (
                <span role="status" aria-live="polite" className="text-muted-foreground">
                  {researchPhase?.trim() ? researchPhase.replace(/^[A-Z_]+:\s*/, "") : "Running…"}
                </span>
              ) : (
                <ReactMarkdown
                  remarkPlugins={[remarkGfm]}
                  components={markdownComponents}
                >
                  {displayMarkdown}
                </ReactMarkdown>
              )}
            </div>

            {/* Action buttons - positioned before the speaker element */}
            <div className="flex flex-wrap justify-start gap-2 mt-2 opacity-100">
              {onRegenerate && (
                 <Button
                   variant="ghost"
                   size="icon"
                   className="h-7 w-7 rounded-full transition-colors"
                   onClick={onRegenerate}
                   title="Regenerate response"
                 >
                   <RefreshCw className="h-3.5 w-3.5" />
                 </Button>
               )}
               <Button
                 variant="ghost"
                 size="icon"
                 className="h-7 w-7 rounded-full transition-colors"
                 onClick={handleCopy}
                 title="Copy full message"
               >
                 {copied ? (
                   <Check className="h-3.5 w-3.5 text-green-500" />
                 ) : (
                   <Copy className="h-3.5 w-3.5" />
                 )}
               </Button>

              {/* Export Response Buttons - Preview and Download PDF */}
              <DropdownMenu>
                <DropdownMenuTrigger asChild>
                  <Button
                    variant="ghost"
                    size="icon"
                    className="h-7 w-7 rounded-full transition-colors"
                    title="Export response"
                    disabled={isExporting}
                  >
                    {isExporting ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    ) : (
                      <Download className="h-3.5 w-3.5" />
                    )}
                  </Button>
                </DropdownMenuTrigger>
                <DropdownMenuContent align="start" className="w-52">
                  <DropdownMenuLabel className="text-xs text-muted-foreground font-normal">
                    Export response
                  </DropdownMenuLabel>
                  <DropdownMenuItem onClick={() => handleExport("html", "single")}>
                    <span className="mr-2">📄</span> Export as HTML
                  </DropdownMenuItem>
                  <DropdownMenuItem onClick={() => handleExport("docx", "single")}>
                    <span className="mr-2">📝</span> Export as Word (.docx)
                  </DropdownMenuItem>
                  {allMessages && allMessages.length > 1 && (
                    <>
                      <DropdownMenuSeparator />
                      <DropdownMenuLabel className="text-xs text-muted-foreground font-normal">
                        Export full conversation
                      </DropdownMenuLabel>
                      <DropdownMenuItem onClick={() => handleExport("html", "conversation")}>
                        <span className="mr-2">📄</span> Conversation as HTML
                      </DropdownMenuItem>
                      <DropdownMenuItem onClick={() => handleExport("docx", "conversation")}>
                        <span className="mr-2">📝</span> Conversation as Word
                      </DropdownMenuItem>
                    </>
                  )}
                </DropdownMenuContent>
              </DropdownMenu>

              {/* Speech Player */}
              <SpeechPlayer
                text={displayMarkdown}
                messageId={messageId}
              />

     {/* PDF Icon Button - Positioned near Email Share button */}
     {!isUser && shouldShowPdfButton(content, userParsed.text) && (
       <PdfIconButton
         pdfUrl={(artifacts as any)?.find((a: any) => a.type === "pdf") ? `/api/artifacts/${(artifacts as any).find((a: any) => a.type === "pdf")?.downloadId}` : `/api/generate-pdf?content=${(globalThis as any).encodeURIComponent(displayMarkdown)}`}
         pdfFilename={(artifacts as any)?.find((a: any) => a.type === "pdf")?.filename || generateSmartFilename(content, `response_${messageId}.pdf`)}
         downloadId={(artifacts as any)?.find((a: any) => a.type === "pdf")?.downloadId || messageId}
         content={displayMarkdown}
         className="h-7 w-7"
       />
     )}

     <EmailShareButton
        text={displayMarkdown}
        messageId={messageId}
      />

      {!isUser && (
        <>
          <Button
            variant="ghost"
            size="icon"
            className={cn(
              "h-7 w-7 rounded-full transition-colors",
              feedbackGiven === "positive" ? "" : "hover:bg-green-50 dark:hover:bg-green-900/20"
            )}
            onClick={() => handleFeedback("positive")}
            title={feedbackGiven === "positive" ? "Remove positive feedback" : "This response was helpful"}
          >
            <ThumbsUp className={cn(
              "h-3.5 w-3.5",
              feedbackGiven === "positive" ? "text-green-600 dark:text-green-400 fill-green-600 dark:fill-green-400" : "text-green-600 dark:text-green-400"
            )} />
          </Button>
          <Button
            variant="ghost"
            size="icon"
            className={cn(
              "h-7 w-7 rounded-full transition-colors",
              feedbackGiven === "negative" ? "" : "hover:bg-red-50 dark:hover:bg-red-900/20"
            )}
            onClick={() => handleFeedback("negative")}
            title={feedbackGiven === "negative" ? "Remove negative feedback" : "This response was not helpful"}
          >
            <ThumbsDown className={cn(
              "h-3.5 w-3.5",
              feedbackGiven === "negative" ? "text-red-600 dark:text-red-400 fill-red-600 dark:fill-red-400" : "text-red-600 dark:text-red-400"
            )} />
          </Button>
        </>
      )}



            </div>


            {!isLoading && followups.length > 0 && onFollowUpClick && (
              <div className="w-full max-w-full space-y-2 pt-1">
                <p className="text-xs font-medium text-muted-foreground flex items-center gap-1.5">
                  <MessageSquare className="h-3.5 w-3.5 shrink-0" aria-hidden />
                  Suggested follow-ups
                </p>
                <div className="flex flex-wrap gap-2" role="group" aria-label="Suggested follow-up questions">
                  {followups.map((q, i) => (
                    <Button
                      key={`${messageId}-fu-${i}`}
                      type="button"
                      variant="outline"
                      size="sm"
                      className="text-left h-auto max-w-full whitespace-normal py-2 px-3 font-normal leading-snug"
                      onClick={() => onFollowUpClick(q)}
                    >
                      {q}
                    </Button>
                  ))}
                </div>
              </div>
            )}

            {sourceTags.length > 0 && (
              <Collapsible open={sourcesOpen} onOpenChange={setSourcesOpen} className="w-full max-w-full">
                <CollapsibleTrigger asChild>
                  <button
                    type="button"
                    className={cn(
                      "flex w-full max-w-full items-center justify-between gap-2 rounded-lg border border-border/60 bg-muted/30 px-3 py-2 text-left text-sm transition-colors",
                      "hover:bg-muted/60 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                    )}
                  >
                    <span className="flex items-center gap-2 min-w-0">
                      <span className="inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-md bg-muted">
                        <Link2 className="h-3.5 w-3.5" />
                      </span>
                      <span className="font-medium text-foreground/90">
                        Sources
                        <span className="ml-2 font-normal text-muted-foreground">({sourceTags.length})</span>
                      </span>
                    </span>
                    <ChevronRight
                      className={cn("h-4 w-4 shrink-0 text-muted-foreground transition-transform duration-200", sourcesOpen && "rotate-90")}
                    />
                  </button>
                </CollapsibleTrigger>
                <CollapsibleContent>
                  <ol className="mt-2 list-decimal space-y-1.5 rounded-lg border border-border/50 bg-muted/15 px-4 py-3 text-xs text-muted-foreground">
                    {sourceTags.map((src, i) => (
                      <li key={`${messageId}-src-${i}`} className="break-words pl-1 leading-relaxed">
                        {src}
                      </li>
                    ))}
                  </ol>
                </CollapsibleContent>
              </Collapsible>
            )}

            {hasReasoningPanel && !contentHasThoughtAction && (
              <Collapsible open={reasoningOpen} onOpenChange={setReasoningOpen} className="w-full max-w-full">
                <CollapsibleTrigger asChild>
                  <button
                    type="button"
                    className={cn(
                      "flex w-full max-w-full items-center justify-between gap-2 rounded-lg border border-border/80 bg-muted/40 px-3 py-2 text-left text-sm text-muted-foreground transition-colors",
                      "hover:bg-muted/70 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                    )}
                  >
                    <span className="flex items-center gap-2 min-w-0">
                      <span className="inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-md bg-muted">
                        <Wrench className="h-3.5 w-3.5" />
                      </span>
                      <span className="truncate font-medium text-foreground/90">
                        Reasoning &amp; tools
                        <span className="ml-2 font-normal text-muted-foreground">
                          {[
                            thinkingSteps?.length ? `${thinkingSteps.length} step${thinkingSteps.length !== 1 ? "s" : ""}` : null,
                            toolCalls?.length ? `${toolCalls.length} tool${toolCalls.length !== 1 ? "s" : ""}` : null,
                            researchPhase?.trim() && !thinkingSteps?.length && !toolCalls?.length
                              ? "Pipeline"
                              : null,
                          ]
                            .filter(Boolean)
                            .join(" · ") || "Details"}
                        </span>
                      </span>
                    </span>
                    <ChevronRight
                      className={cn("h-4 w-4 shrink-0 text-muted-foreground transition-transform duration-200", reasoningOpen && "rotate-90")}
                    />
                  </button>
                </CollapsibleTrigger>
                <CollapsibleContent className="data-[state=closed]:animate-out data-[state=open]:animate-in">
                  <div className="mt-2 space-y-3 rounded-lg border border-border/60 bg-muted/20 px-3 py-3 text-sm">
                    {researchPhase?.trim() && (
                      <div>
                        <p className="mb-1 text-xs font-semibold uppercase tracking-wide text-muted-foreground">Phase</p>
                        <p className="text-foreground/90">{researchPhase}</p>
                      </div>
                    )}
                    {thinkingSteps && thinkingSteps.length > 0 && (
                      <div>
                        <p className="mb-1.5 text-xs font-semibold uppercase tracking-wide text-muted-foreground">Thinking</p>
                        <ul className="list-none space-y-2">
                          {thinkingSteps.map((step, i) => (
                            <li
                              key={`${messageId}-th-${i}`}
                              className="rounded-md border border-border/50 bg-background/60 px-2.5 py-2 text-foreground/90 leading-snug"
                            >
                              {step}
                            </li>
                          ))}
                        </ul>
                      </div>
                    )}
                    {toolCalls && toolCalls.length > 0 && (
                      <div>
                        <p className="mb-1.5 text-xs font-semibold uppercase tracking-wide text-muted-foreground">Tool calls</p>
                        <ul className="space-y-3">
                          {toolCalls.map((tc, i) => (
                            <li
                              key={`${messageId}-tc-${i}`}
                              className="rounded-md border border-border/50 bg-background/60 p-2.5 font-mono text-xs leading-relaxed"
                            >
                              <div className="mb-1 font-semibold text-primary">{tc.tool}</div>
                              <pre className="mb-1 max-h-40 overflow-auto whitespace-pre-wrap break-all text-[11px] text-muted-foreground">
                                {JSON.stringify(tc.args, null, 2)}
                              </pre>
                              {tc.result !== undefined && (
                                <div className="mt-2 border-t border-border/50 pt-2 text-[11px] text-foreground/85">
                                  <span className="font-semibold text-muted-foreground">Result: </span>
                                  <span className="whitespace-pre-wrap break-words">{tc.result}</span>
                                </div>
                              )}
                            </li>
                          ))}
                        </ul>
                      </div>
                    )}
                  </div>
                </CollapsibleContent>
              </Collapsible>
            )}
          </div>
        )}
      </div>
      
      {/* Feedback Modal */}
      {feedbackModalOpen && feedbackType && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 backdrop-blur-sm">
          <div className="bg-card border border-border rounded-lg shadow-lg w-full max-w-md mx-4 p-6">
            <div className="flex items-center justify-between mb-4">
              <h3 className="text-lg font-semibold text-foreground">
                {feedbackType === "positive" ? "Positive Feedback" : "Negative Feedback"}
              </h3>
              <button
                onClick={handleCancelFeedback}
                className="text-muted-foreground hover:text-foreground transition-colors"
                aria-label="Close feedback modal"
              >
                <span className="sr-only">Close</span>
                <svg className="h-5 w-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M6 18L18 6M6 6l12 12" />
                </svg>
              </button>
            </div>

            <div className="mb-4">
              <p className="text-sm text-muted-foreground mb-2">
                {feedbackType === "positive"
                  ? "Thank you for your positive feedback!"
                  : "We're sorry this wasn't helpful. Please tell us how we can improve:"}
              </p>

              <textarea
                value={feedbackComment}
                onChange={(e) => {
                  if (e.target.value.length <= 500) {
                    setFeedbackComment(e.target.value);
                  }
                }}
                className={cn(
                  "w-full min-h-[120px] bg-background border border-border rounded-md px-3 py-2 text-foreground resize-none focus:outline-none focus:ring-2 focus:ring-primary",
                  feedbackType === "negative" && feedbackComment.length === 0 && "border-red-300"
                )}
                placeholder={
                  feedbackType === "positive"
                    ? "Optional: Add details about what you liked"
                    : "Required: Please explain what could be improved"
                }
              />

              {feedbackType === "negative" && feedbackComment.length === 0 && (
                <p className="text-xs text-red-600 dark:text-red-400 mt-1">
                  Please provide feedback to submit
                </p>
              )}

              <div className="flex justify-between mt-2">
                <p className="text-xs text-muted-foreground">
                  {feedbackComment.length}/500 characters
                </p>
                {feedbackComment.length > 400 && (
                  <p className="text-xs text-amber-600 dark:text-amber-400">
                    {500 - feedbackComment.length} characters remaining
                  </p>
                )}
              </div>
            </div>

            <div className="flex justify-end gap-3">
              <Button
                variant="outline"
                onClick={handleCancelFeedback}
                disabled={isSubmittingFeedback}
              >
                Cancel
              </Button>
              <Button
                onClick={handleSubmitFeedback}
                disabled={isSubmittingFeedback || (feedbackType === "negative" && feedbackComment.length === 0)}
              >
                {isSubmittingFeedback ? (
                  <>
                    <Loader2 className="h-4 w-4 mr-2 animate-spin" />
                    Submitting...
                  </>
                ) : (
                  "Submit Feedback"
                )}
              </Button>
            </div>
          </div>
        </div>
      )}

      {/* Summary Dialog */}
      {parsedCommand && parsedCommand.type === 'summary_dialog' && (
        <SummaryDialog
          open={showSummaryDialog}
          onOpenChange={setShowSummaryDialog}
          config={parsedCommand.config}
          onGenerate={handleSummaryGenerate}
        />
      )}

      {/* PDF Viewer Dialog */}
      {currentPdfData && (
        <div className="relative">
          <PdfViewerSplitView
            pdfUrl={currentPdfData.url}
            pdfFilename={currentPdfData.filename}
            downloadId={currentPdfData.downloadId}
            content={currentPdfData.content}
            onClose={() => {
              setPdfViewerOpen(false);
              setCurrentPdfData(null);
            }}
          />
        </div>
      )}
    </div>
  );
}

