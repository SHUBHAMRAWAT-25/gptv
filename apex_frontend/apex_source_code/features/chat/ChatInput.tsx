"use client";

import { ChatCheckbox } from "@/features/chat/ChatCheckbox";

declare global {
  interface Window {
    SpeechRecognition?: any;
    webkitSpeechRecognition?: any;
  }
}

import { useRef, useState, useEffect, useLayoutEffect, useCallback } from "react";

import { useTheme } from "next-themes";

import { cn } from "@/lib/utils";

import { Button } from "@/components/ui/button";

import { Send, Loader2, X, Sparkles, Mic, StopCircle, Pause, Play, Check, Paperclip } from "lucide-react";

import { getLoginIdSync as getLoginId, getSessionId } from "@/lib/api/api-client-helpers";

import { getJWTToken } from "@/lib/api/api-client";
import { formatErrorForUser } from "@/lib/api/error-handler";

import {
  CHAT_FILE_ACCEPT,
  CHAT_ALLOWED_TYPES_LABEL,
  isChatAttachmentAllowed,
  isVisionImageFilename,
} from "@/lib/config/allowed-uploads";

import { useToast } from "@/hooks/use-toast";

import { CHAT_MAX_ATTACHMENTS_PER_MESSAGE } from "@/lib/chat/long-paste-as-document";

import { getChatConfig } from "@/lib/config";

import { selectAttachments } from "@/lib/chat/attachment-selection";
import { KNOWLEDGE_BASE_MODE } from "@/features/knowledge-base/useKnowledgeBaseStatus";

import {
  autocorrectLastWord,
  fetchSpellingAdvice,
  peekSpellingAdvice,
  wordAtCaret,
  type SpellingAdvice,
} from "@/lib/chat/spellcheck";

// SummaryDialog is handled in WelcomeScreen when chat API returns command

interface ChatInputProps {

  onSendMessage?: (message: string, files?: File[], sessionId?: string, hint?: string | null) => void;

  onCheck?: (message: string) => void; // Callback when Check button is clicked

  disabled?: boolean;

  /** When true, blocks sending but keeps the text field editable (e.g. while a reply streams). */
  sendDisabled?: boolean;

  sessionId?: string | null; // Optional sessionId from conversation, falls back to global sessionId

  selectedMode?: string | null; // Selected assistant mode: "email assistant", "image summary", "pdf summary", "code debugger", or "meeting notes"

  onModeChange?: (mode: string | null) => void; // Callback when mode changes

  /** When set with onDetailedAnswerChange, checkbox is controlled (e.g. WelcomeScreen). */
  detailedAnswer?: boolean;

  onDetailedAnswerChange?: (value: boolean) => void;

  /** When set, populates the input with this sample prompt (clears after consumption). */
  suggestedPrompt?: string;

  /** Called with the enhanced text when prompt enhancement succeeds. */
  onEnhancedPrompt?: (enhanced: string) => void;
  hasActiveDeck?: boolean;

  pptWizardEnabled?: boolean;

  /** Focus the text area on mount (e.g. bottom composer after first message). */
  autoFocus?: boolean;

}

interface FileUploadState {

  file: File;

  status: "pending" | "uploading" | "success" | "error";

  error?: string;

}

const chatConfig = getChatConfig();
const MAX_FILE_SIZE = chatConfig.maxFileSize; // 50 MB per file

const MAX_FILES = chatConfig.maxAttachments;

const MAX_CHARACTERS = chatConfig.maxCharacters; // Maximum character limit for text input

/** Backend vision path only consumes these; keep chat attachments consistent. */
function attachmentMixError(
  existing: { file: File }[],
  incoming: File
): string | null {
  const incomingIsVision = isVisionImageFilename(incoming.name);
  const hasImage = existing.some((s) => isVisionImageFilename(s.file.name));
  const hasNonImage = existing.some((s) => !isVisionImageFilename(s.file.name));
  if (incomingIsVision && hasNonImage) {
    return "Remove document attachments before adding images.";
  }
  if (!incomingIsVision && hasImage) {
    return "Remove image attachments before adding documents (CSV, PDF, code, etc.).";
  }
  return null;
}

function attachmentBatchMixError(
  existing: { file: File }[],
  incoming: File[]
): string | null {
  if (incoming.length === 0) return null;
  const incomingHasImage = incoming.some((f) => isVisionImageFilename(f.name));
  const incomingHasNonImage = incoming.some((f) => !isVisionImageFilename(f.name));
  const hasExistingImage = existing.some((s) => isVisionImageFilename(s.file.name));
  const hasExistingNonImage = existing.some((s) => !isVisionImageFilename(s.file.name));
  const hasImage = hasExistingImage || incomingHasImage;
  const hasNonImage = hasExistingNonImage || incomingHasNonImage;
  if (hasImage && hasNonImage) {
    return "Do not mix images with other file types in one message. Use only images or only documents.";
  }
  return null;
}

const MIN_TEXTAREA_HEIGHT = 56; // Minimum height in pixels (matches py-4 padding)

const MAX_TEXTAREA_HEIGHT = 200; // Maximum height before scrollbar appears

/**
 * Generates a unique filename by appending a timestamp to the original filename
 * Format: originalname_timestamp.ext
 */
function generateUniqueFilename(originalFile: File): string {

  const timestamp = Date.now();

  const lastDotIndex = originalFile.name.lastIndexOf(".");

  if (lastDotIndex === -1) {

    // No extension

    return `${originalFile.name}_${timestamp}`;

  }

  const nameWithoutExt = originalFile.name.substring(0, lastDotIndex);

  const extension = originalFile.name.substring(lastDotIndex);

  return `${nameWithoutExt}_${timestamp}${extension}`;

}

/**
 * Creates a new File object with the same content but a different filename
 */
async function createRenamedFile(originalFile: File, newFilename: string): Promise<File> {

  const fileContent = await originalFile.arrayBuffer();

  return new File([fileContent], newFilename, {

    type: originalFile.type,

    lastModified: originalFile.lastModified,

  });

}

export function ChatInput({
  onSendMessage,
  onCheck,
  disabled,
  sendDisabled = false,
  sessionId,
  selectedMode,
  onModeChange,
  detailedAnswer: detailedAnswerProp,
  onDetailedAnswerChange,
  suggestedPrompt,
  onEnhancedPrompt,
  hasActiveDeck = false,
  pptWizardEnabled = true,
  autoFocus = false,
}: ChatInputProps) {

  const { theme } = useTheme();

  const [mounted, setMounted] = useState(false);

  const [message, setMessage] = useState("");

  const [caret, setCaret] = useState(0);

  const [spellBarEnabled, setSpellBarEnabled] = useState(false);

  const [spellAdvice, setSpellAdvice] = useState<SpellingAdvice | null>(null);

  const [spellRange, setSpellRange] = useState<{ start: number; end: number } | null>(null);

  const learnedRef = useRef<Set<string>>(new Set());

  const undoSpellRef = useRef<{
    start: number;
    typed: string;
    corrected: string;
    delimiter: string;
  } | null>(null);

  const pendingCaretRef = useRef<number | null>(null);

  const [isEnhancing, setIsEnhancing] = useState(false);

  const [isListening, setIsListening] = useState(false);

  const [speechError, setSpeechError] = useState<string | null>(null);

  const [uploadedFiles, setUploadedFiles] = useState<FileUploadState[]>([]);

  // Synchronous mirror of uploadedFiles, so several files added in one go
  // (multi-select, drop, paste) see an accurate count before React re-renders.
  const uploadedFilesRef = useRef<FileUploadState[]>([]);

  useEffect(() => {
    uploadedFilesRef.current = uploadedFiles;
  }, [uploadedFiles]);

  // Dialog state removed - dialog is handled in WelcomeScreen when chat API returns command

  const [isDragging, setIsDragging] = useState(false);

  const [internalDetailed, setInternalDetailed] = useState(false);

  const detailedControlled = detailedAnswerProp !== undefined;

  const effectiveDetailed = detailedControlled ? !!detailedAnswerProp : internalDetailed;

  const setEffectiveDetailed = (v: boolean) => {
    onDetailedAnswerChange?.(v);
    if (!detailedControlled) {
     setInternalDetailed(v);
    }
  };

  const fileInputRef = useRef<HTMLInputElement>(null);

  const textareaRef = useRef<HTMLTextAreaElement>(null);

  const focusTextarea = useCallback(() => {
    const el = textareaRef.current;
    if (!el || disabled) return;
    requestAnimationFrame(() => {
      requestAnimationFrame(() => {
        el.focus({ preventScroll: true });
      });
    });
  }, [disabled]);

  const prevSendDisabledRef = useRef(sendDisabled);
  useEffect(() => {
    if (prevSendDisabledRef.current && !sendDisabled) {
      focusTextarea();
    }
    prevSendDisabledRef.current = sendDisabled;
  }, [sendDisabled, focusTextarea]);

  const clearComposerAfterSend = useCallback(() => {
    setMessage("");
    setUploadedFiles([]);
    if (fileInputRef.current) {
      fileInputRef.current.value = "";
    }
    focusTextarea();
  }, [focusTextarea]);

  useEffect(() => {
    if (autoFocus) {
      focusTextarea();
    }
  }, [autoFocus, focusTextarea]);

  const recognitionRef = useRef<any>(null);
  const isListeningRef = useRef(false);
  const isStoppingRef = useRef(false);

  const isGeneratingRef = useRef(false);

  const { toast } = useToast();

  const hasVisionImageAttached = uploadedFiles.some((s) =>
    isVisionImageFilename(s.file.name)
  );

  useEffect(() => {

    setMounted(true);

  }, []);

  useEffect(() => {
    const media = window.matchMedia("(hover: hover) and (pointer: fine)");
    const update = () => setSpellBarEnabled(media.matches);
    update();
    media.addEventListener("change", update);
    return () => media.removeEventListener("change", update);
  }, []);

  useEffect(() => {
    try {
      const raw = sessionStorage.getItem("apex-spell-learned");
      if (raw) {
        const parsed = JSON.parse(raw) as unknown;
        if (Array.isArray(parsed)) {
          learnedRef.current = new Set(
            parsed.filter((word): word is string => typeof word === "string").slice(-500)
          );
        }
      }
    } catch {
      /* ignore private-mode storage failures */
    }
  }, []);

  useLayoutEffect(() => {
    const pos = pendingCaretRef.current;
    if (pos == null) return;
    pendingCaretRef.current = null;
    const el = textareaRef.current;
    if (!el) return;
    el.setSelectionRange(pos, pos);
  }, [message]);

  const applySpellText = useCallback((start: number, end: number, insertion: string) => {
    const current = textareaRef.current?.value ?? message;
    const next = current.slice(0, start) + insertion + current.slice(end);
    if (next.length > MAX_CHARACTERS) return false;
    const pos = start + insertion.length;
    pendingCaretRef.current = pos;
    setCaret(pos);
    setMessage(next);
    return true;
  }, [message]);

  const rememberWord = useCallback((word: string) => {
    const key = word.toLowerCase();
    if (!key) return;
    const next = [...learnedRef.current, key].slice(-500);
    learnedRef.current = new Set(next);
    try {
      sessionStorage.setItem("apex-spell-learned", JSON.stringify(next));
    } catch {
      /* ignore private-mode storage failures */
    }
  }, []);

  const acceptSuggestion = useCallback((suggestion: string) => {
    if (!spellRange) return;
    const current = textareaRef.current?.value ?? message;
    const boundary = current[spellRange.end] ?? "";
    const insertion = boundary === " " || boundary === "\n" ? suggestion : `${suggestion} `;
    if (applySpellText(spellRange.start, spellRange.end, insertion)) {
      undoSpellRef.current = null;
      setSpellAdvice(null);
      setSpellRange(null);
    }
  }, [applySpellText, message, spellRange]);

  useEffect(() => {
    if (!spellBarEnabled || selectedMode === "code debugger" || isListening) {
      setSpellAdvice(null);
      setSpellRange(null);
      return;
    }
    const range = wordAtCaret(message, caret);
    if (!range) {
      setSpellAdvice(null);
      setSpellRange(null);
      return;
    }
    let cancelled = false;
    const timer = window.setTimeout(() => {
      void fetchSpellingAdvice(range.word, learnedRef.current).then((advice) => {
        if (cancelled) return;
        if (!advice) {
          setSpellAdvice(null);
          setSpellRange(null);
          return;
        }
        setSpellAdvice(advice);
        setSpellRange({ start: range.start, end: range.end });
      });
    }, 120);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [message, caret, spellBarEnabled, selectedMode, isListening]);

  // Initialize speech recognition
  useEffect(() => {
    if (typeof window === "undefined") return;

    // Prefer offline speech recognition API for better reliability and privacy
    const isSpeechRecognitionSupported = typeof (window as any).SpeechRecognition !== "undefined" ||
                                        typeof (window as any).webkitSpeechRecognition !== "undefined";

    if (!isSpeechRecognitionSupported) {
      console.warn("Speech recognition not supported in this browser");
      return;
    }

    const SpeechRecognition = (window as any).SpeechRecognition || (window as any).webkitSpeechRecognition;
    const recognition = new SpeechRecognition();

    // Log which API is being used (for debugging)
    const apiName = SpeechRecognition.name || "webkitSpeechRecognition";
    console.log("Using Speech Recognition API:", apiName, "- Offline mode preferred for reliability and privacy");

    // Detect Edge browser
    const isEdge = /Edg/.test(navigator.userAgent);
    if (isEdge) {
      console.log("Detected Microsoft Edge browser - using offline speech recognition");
    }

    // Configure for offline usage
    recognition.continuous = true;
    recognition.interimResults = true;
    recognition.lang = "en-US";

    // Try to force offline mode if available
    if (recognition.grammars) {
      try {
        // Attempt to use offline grammars if supported
        recognition.grammars = [];
      } catch (e) {
        console.log("Offline grammars not supported, using default recognition");
      }
    }

    recognition.onstart = () => {
      setIsListening(true);
      isListeningRef.current = true;
      setSpeechError(null);
      isStoppingRef.current = false;
    };

    recognition.onerror = (event: any) => {
      console.error("Speech recognition error:", event.error, "Event details:", event);
      setIsListening(false);
      isListeningRef.current = false;

      let errorMessage = "Speech recognition error";
      if (event.error === "not-allowed") {
        errorMessage = "Microphone access denied. Please enable microphone permission in Edge settings (edge://settings/content/microphone).";
      } else if (event.error === "no-speech") {
        errorMessage = "No speech detected. Please speak clearly.";
      } else if (event.error === "audio-capture") {
        errorMessage = "Microphone not available. Please check your microphone settings.";
      } else if (event.error === "network") {
        errorMessage = "Offline mode recommended. Network error. Please check your internet connection or use offline speech recognition.";
      } else if (event.error === "service-not-allowed") {
        errorMessage = "Speech recognition service not allowed. Please enable it in Edge settings (edge://settings/content/speech).";
      } else {
        errorMessage = `Speech recognition error: ${event.error}. Please check Edge settings (edge://settings/content/speech).`;
      }

      setSpeechError(errorMessage);
    };

    recognition.onend = () => {
      setIsListening(false);
      isListeningRef.current = false;
    };

    recognition.onresult = (event: any) => {
      let transcript = "";

      for (let i = 0; i < event.results.length; i++) {
        const result = event.results[i];
        // Use both interim and final results for real-time feedback
        transcript += result[0].transcript;
      }

      // Update message with the current transcript
      if (transcript) {
        // Preserve existing content and append new transcript
        const currentMessage = message;
        const newMessage = currentMessage + transcript;
        setMessage(newMessage);

        setTimeout(() => {
          textareaRef.current?.focus();
        }, 100);
      }
    };

    recognitionRef.current = recognition;

    return () => {
      if (recognition) {
        recognition.stop();
      }
    };
  }, []);

  useEffect(() => {
    if (selectedMode === "helpdesk-chatbot" && !detailedControlled) {
      setInternalDetailed(false);
    }
  }, [selectedMode, detailedControlled]);

  // Populate input with guided sample prompt when a mode is selected
  useEffect(() => {
    if (!suggestedPrompt) return;
    setMessage(suggestedPrompt);
    setCaret(suggestedPrompt.length);
    focusTextarea();
  }, [suggestedPrompt, focusTextarea]);

  const handleEnhance = useCallback(async () => {
    if (!message.trim() || isEnhancing) return;
    setIsEnhancing(true);
    try {
      const jwtToken = await getJWTToken();
      // Always send x-session-id so the backend ACL can match jti to the stored session_id.
      // Fall back to the global session when no conversation session is active.
      const effectiveSessionId = sessionId || getSessionId();
      const enhanceHeaders: Record<string, string> = { 'Content-Type': 'application/json' };
      if (jwtToken) enhanceHeaders['Authorization'] = `Bearer ${jwtToken}`;
      enhanceHeaders['x-session-id'] = effectiveSessionId;
      const res = await fetch('/api/enhance-prompt', {
        method: 'POST',
        headers: enhanceHeaders,
        body: JSON.stringify({ text: message, sessionId: effectiveSessionId, loginId: getLoginId() }),
      });
      if (res.ok) {
        const data = await res.json() as { success: boolean; enhanced?: string; blocked?: boolean };
        if (data.blocked) {
          toast({ title: 'Prompt not enhanced', description: 'Code generation is not permitted in this environment.', variant: 'destructive' });
        } else if (data.success && data.enhanced && data.enhanced !== message) {
          setMessage(data.enhanced);
          setTimeout(() => textareaRef.current?.focus(), 50);
        }
      } else {
        let description = "Could not enhance your prompt. Please try again.";
        try {
          const err = (await res.json()) as { message?: string };
          if (err.message) description = err.message;
        } catch {
          /* ignore */
        }
        toast({ title: "Enhancement failed", description, variant: "destructive" });
      }
    } catch (err) {
      toast({
        title: "Enhancement failed",
        description: formatErrorForUser(err),
        variant: "destructive",
      });
    } finally {
      setIsEnhancing(false);
    }
  }, [message, sessionId, isEnhancing, toast]);

  // Auto-resize textarea and handle scrollbar

  useEffect(() => {

    const textarea = textareaRef.current;

    if (!textarea) return;

    // Reset height to auto to get the correct scrollHeight

    textarea.style.height = 'auto';

    // Calculate the new height based on content

    const scrollHeight = textarea.scrollHeight;

    // Set height within min/max bounds

    if (scrollHeight <= MIN_TEXTAREA_HEIGHT) {

      textarea.style.height = `${MIN_TEXTAREA_HEIGHT}px`;

      textarea.style.overflowY = 'hidden';

    } else if (scrollHeight <= MAX_TEXTAREA_HEIGHT) {

      textarea.style.height = `${scrollHeight}px`;

      textarea.style.overflowY = 'hidden';

    } else {

      textarea.style.height = `${MAX_TEXTAREA_HEIGHT}px`;

      textarea.style.overflowY = 'auto';

    }

  }, [message]);

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();

    // Stop speech recognition when submitting and wait for it to complete
    if (isListeningRef.current) {
      try {
        recognitionRef.current?.stop();
        setIsListening(false);
        isListeningRef.current = false;
        isStoppingRef.current = true;
      } catch (err) {
        console.log("Error stopping speech recognition on submit:", err);
      }
    }

    // Wait a brief moment to ensure speech recognition has stopped
    setTimeout(async () => {
      const successfulFiles = uploadedFiles
        .filter((f) => f.status === "success")
        .map((f) => f.file);
    // Validate file upload for PDF summary mode
      if (selectedMode === "pdf summary" && successfulFiles.length === 0) {
        toast({
          title: "File upload required",
          description: "Please upload a PDF file to generate a summary.",
          variant: "destructive",
        });
        focusTextarea();
        return;
      }

    // Validate file upload for deep research mode
      if (selectedMode === "deep research" && successfulFiles.length === 0) {
        toast({
          title: "File upload required",
          description: "Please upload files for in-depth research analysis.",
          variant: "destructive",
        });
        focusTextarea();
        return;
      }

      // Validate file upload for image summary mode
      if (selectedMode === "image summary" && successfulFiles.length === 0) {
        toast({
          title: "File upload required",
          description: "Please upload an image file to generate a summary.",
          variant: "destructive",
        });
        focusTextarea();
        return;
      }

      // Validate file upload for code debugger mode
      if (selectedMode === "code debugger" && successfulFiles.length === 0) {
        toast({
          title: "File upload required",
          description: "Please upload a code file to debug.",
          variant: "destructive",
        });
        focusTextarea();
        return;
      }

      // For email assistant mode, use onCheck to trigger dual LLM response
      const canSend = !disabled && !sendDisabled;
      const typedMessage = message.trim();
      const messageForSend =
        selectedMode === "code debugger"
          ? typedMessage
          : await autocorrectLastWord(typedMessage, learnedRef.current);
      if (selectedMode === "email assistant" && messageForSend && canSend) {
        onCheck?.(messageForSend);
        clearComposerAfterSend();
        return;
      }

      if ((messageForSend || successfulFiles.length > 0) && canSend) {

        const hasFiles = successfulFiles.length > 0;

        const hasMessage = messageForSend.length > 0;

        // Determine hint based on selected mode

        let hint: string | null = null;

        let messageToSend = messageForSend;

        if (selectedMode === "image summary") {

          hint = "image summary";

        } else if (selectedMode === "pdf summary") {

          hint = "pdf summary";

        } else if (selectedMode === KNOWLEDGE_BASE_MODE) {

          hint = KNOWLEDGE_BASE_MODE; // answered from the NSE circulars knowledge base

        } else if (selectedMode === "code debugger") {

          hint = "code debugger";

          // Prepend the instruction message for code debugger

          if (messageToSend) {

            messageToSend = "Act like you are a senior developer and debug this code\n\n." + messageToSend;

          } else {

            messageToSend = "Act like you are a senior developer and debug this code";

          }

        }
        else if (selectedMode === "meeting notes") {

          hint = "CONTROL_KEY-mom|request_type-bubble";
          //  if (messageToSend) {

          //  messageToSend = "Create a minutes of meeting for attached document\n\n" ;

          // } else {

          //  messageToSend = "Create a minutes of meeting for attached document";

          // }

        }

        // For image summary mode, don't show dialog even if input is blank

        // Just send with hint if files are attached (or if message is provided)

        if (selectedMode === "image summary" && hasFiles) {

          onSendMessage?.(messageToSend, successfulFiles, sessionId || undefined, hint);

          clearComposerAfterSend();

          return;

        }

        // For meeting notes mode, don't show dialog even if input is blank

        // Just send with hint if files are attached (or if message is provided)

        if (selectedMode === "meeting notes" && hasFiles) {
          // console.log('*****************hint************',hint)

          onSendMessage?.(messageToSend, successfulFiles, sessionId || undefined, hint);

          clearComposerAfterSend();

          // Don't reset mode - keep selected bubble visible

          return;

        }

        // Send message - dialog will open automatically when chat API returns command in response

        // The command detection is handled in WelcomeScreen during streaming

        onSendMessage?.(messageToSend, successfulFiles, sessionId || undefined, hint);

        clearComposerAfterSend();
        // Don't reset mode - keep selected bubble visible
      }
    }, 200);
  };

  // Dialog handling removed - SummaryDialog is now handled in WelcomeScreen

  // when chat API returns command in the stream response

  // Shared function to process and validate files

  const processFile = async (file: File) => {

    // Explicitly reject zip files

    const fileExtension = file.name.split('.').pop()?.toLowerCase();

    if (fileExtension === 'zip') {

      toast({

        title: "Zip files not allowed",

        description: "Zip file uploads are restricted. Please extract the files and upload them individually.",

        variant: "destructive",

      });

      return false;

    }

    const skipAttachmentMix =
      selectedMode === "email assistant" ||
      selectedMode === "image summary" ||
      selectedMode === "pdf summary" ||
      selectedMode === "code debugger";

    if (!skipAttachmentMix) {

      const mixErr = attachmentMixError(uploadedFiles, file);

      if (mixErr) {

        toast({

          title: "Invalid attachments",

          description: mixErr,

          variant: "destructive",

        });

        return false;

      }

    }

    // Validate file type based on selected mode

    if (selectedMode === "email assistant") {

      // Only allow email files for email assistant

      const emailExtensions = ['eml', 'msg'];

      if (!fileExtension || !emailExtensions.includes(fileExtension)) {

        toast({

          title: "Invalid file type",

          description: "Email Assistant mode only accepts email files (.eml, .msg). Please select an email file.",

          variant: "destructive",

        });

        return false;

      }

    } else if (selectedMode === "image summary") {

      // Only allow image files for image summary (aligned with backend vision inputs)

      const imageExtensions = ['png', 'jpeg', 'jpg', 'webp', 'gif'];

      if (!fileExtension || !imageExtensions.includes(fileExtension)) {

        toast({

          title: "Invalid file type",

          description: "Image Summary mode only accepts image files (PNG, JPEG, WebP, GIF). Please select an image file.",

          variant: "destructive",

        });

        return false;

      }

    } else if (selectedMode === "pdf summary") {

      // Only allow PDF files for pdf summary

      if (fileExtension !== 'pdf') {

        toast({

          title: "Invalid file type",

          description: "PDF Summary mode only accepts PDF files. Please select a PDF file.",

          variant: "destructive",

        });

        return false;

      }

    } else if (selectedMode === "deep research") {

      // Allow various document types for deep research

      const researchExtensions = ['pdf', 'docx', 'doc', 'pptx', 'ppt', 'txt', 'csv', 'xlsx', 'xls', 'md', 'markdown'];

      if (!fileExtension || !researchExtensions.includes(fileExtension)) {

        toast({

          title: "Invalid file type",

          description: "Deep Research mode accepts documents (PDF, Word, PowerPoint, Excel, TXT, CSV, Markdown).",

          variant: "destructive",

        });

        return false;

      }

    } else if (selectedMode === "meeting notes") {

      // Only allow transcript/document files for meeting notes

      const transcriptExtensions = ['txt', 'docx', 'pdf', 'doc', 'vtt', 'srt'];

      if (!fileExtension || !transcriptExtensions.includes(fileExtension)) {

        toast({

          title: "Invalid file type",

          description: "Meeting Notes mode accepts transcripts (.txt, .doc, .docx, .pdf) or subtitles (.vtt, .srt).",

          variant: "destructive",

        });

        return false;

      }
    } else if (selectedMode === "code debugger") {
      // Only allow code files for code debugger
      const codeExtensions = ['py', 'java', 'ts', 'tsx', 'js', 'jsx', 'mjs', 'cjs', 'css', 'scss', 'sass', 'less', 'go', 'rs', 'rb', 'php', 'c', 'cpp', 'h', 'hpp', 'cs', 'swift', 'kt', 'kts', 'scala', 'sh', 'bash', 'bat', 'ps1', 'dockerfile', 'jsp', 'jspf', 'json', 'xml', 'yaml', 'yml', 'sql', 'properties', 'cfg', 'ini', 'env', 'txt', 'md', 'markdown', 'log'];
      if (!fileExtension || !codeExtensions.includes(fileExtension)) {
        toast({
          title: "Invalid file type",
          description: "Code Debugger mode only accepts code files (e.g., .py, .ts, .js, .java, .cpp, .go, .rs, .rb, .php, .cs, .swift, .kt, .scala, .sh, .bash, .dockerfile, .json, .xml, .yaml, .sql, .txt, .md).",
          variant: "destructive",
        });
        return false;
      }
    } else {

      // For other modes, use general validation

      if (!fileExtension || !isChatAttachmentAllowed(file.name)) {

        toast({

          title: "Invalid file type",

          description: `${CHAT_ALLOWED_TYPES_LABEL}. Your file type is not supported.`,

          variant: "destructive",

        });

        return false;

      }

    }

    // Validate file size

    if (file.size > MAX_FILE_SIZE) {

      toast({

        title: "File size exceeded",

        description: `The file "${file.name}" exceeds the 500 MB limit. Please select a smaller file.`,

        variant: "destructive",

      });

      return false;

    }

    // Append to list (never replace) — functional update so multi-select & sequential adds see correct count

    if (uploadedFilesRef.current.length >= MAX_FILES) {

      toast({

        title: "File limit reached",

        description: `You can upload up to ${MAX_FILES} files per message. Please remove a file first.`,

        variant: "destructive",

      });

      return false;

    }

    // Reserve the slot synchronously, then append (never replace)
    const entry: FileUploadState = { file, status: "pending" };

    uploadedFilesRef.current = [...uploadedFilesRef.current, entry];

    setUploadedFiles((prev) => [...prev, entry]);

    // Upload the file

    await uploadSingleFile(file);

    return true;

  };

  /**
   * Shared entry point for the file picker, drag-and-drop and paste.
   * Adds as many of the incoming files as fit under MAX_FILES (skipping
   * files that are already attached) and uploads them in parallel.
   */
  const addFiles = async (incoming: File[]) => {
    if (incoming.length === 0) {
      return;
    }

    const existing = uploadedFilesRef.current;

    const { accepted, duplicates, overLimit } = selectAttachments(
      existing.map((s) => s.file),
      incoming,
      MAX_FILES
    );

    if (duplicates.length > 0) {
      toast({
        title: "Already attached",
        description: `${duplicates.map((f) => f.name).join(", ")} ${duplicates.length === 1 ? "is" : "are"} already attached.`,
      });
    }

    if (accepted.length === 0) {
      if (overLimit.length > 0) {
        toast({
          title: "File limit reached",
          description: `You can upload up to ${MAX_FILES} files per message. Please remove a file first.`,
          variant: "destructive",
        });
      }
      return;
    }

    const skipAttachmentMix =
      selectedMode === "email assistant" ||
      selectedMode === "image summary" ||
      selectedMode === "pdf summary" ||
      selectedMode === "code debugger";

    if (!skipAttachmentMix) {
      const batchErr = attachmentBatchMixError(existing, accepted);

      if (batchErr) {
        toast({
          title: "Invalid attachments",
          description: batchErr,
          variant: "destructive",
        });

        return;
      }
    }

    if (overLimit.length > 0) {
      toast({
        title: "File limit reached",
        description: `Only ${accepted.length} more file${accepted.length === 1 ? "" : "s"} added. You can upload up to ${MAX_FILES} files per message. Not added: ${overLimit.map((f) => f.name).join(", ")}.`,
        variant: "destructive",
      });
    }

    await Promise.all(accepted.map((file) => processFile(file)));
  };

  const handleFileSelect = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const files = Array.from(e.target.files || []);

    // Clear the input right away so the same file can be picked again later
    if (fileInputRef.current) {
      fileInputRef.current.value = "";
    }

    await addFiles(files);
  };

  const uploadSingleFile = async (file: File) => {

    // Update status to uploading

    setUploadedFiles((prev) =>
      prev.map((f) =>
        f.file === file ? { ...f, status: "uploading" as const } : f
      )
    );

    try {
      // Generate a unique filename to avoid backend duplicate filename errors

      const uniqueFilename = generateUniqueFilename(file);

      const renamedFile = await createRenamedFile(file, uniqueFilename);

      // Upload the renamed file (backend receives unique filename)

      // But we continue to display the original filename in the UI

      // Upload file via API route

      // Use provided sessionId (from conversation) or fall back to global sessionId

      const sessionIdToUse = sessionId || getSessionId();

      const formData = new FormData();

      formData.append('file', renamedFile);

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
        let failMessage = "Upload failed.";
        try {
          const errorData = (await response.json()) as { message?: string };
          if (errorData.message) failMessage = errorData.message;
        } catch {
          failMessage = formatErrorForUser(new Error(`Upload failed (${response.status})`));
        }
        throw new Error(failMessage);
      }

      const result = await response.json();

      // Note: Command with dialog config comes from Chat API response, not Upload API

      // The Chat API will send the command in the stream when document is attached without prompt

      // This is handled in WelcomeScreen during streaming

      // Update status to success

      setUploadedFiles((prev) =>
        prev.map((f) =>
          f.file === file
            ? { ...f, status: "success" as const, error: undefined }
            : f
        )
      );

    } catch (error) {
      const errorMessage = formatErrorForUser(error);

      // Update status to error

      setUploadedFiles((prev) =>
        prev.map((f) =>
          f.file === file
            ? { ...f, status: "error" as const, error: errorMessage }
            : f
        )
      );

      // Show error toast (using original filename for user display)

      toast({

        title: "Upload failed",

        description: `${file.name}: ${errorMessage}`,

        variant: "destructive",

      });

    }

  };

  const handlePinClick = () => {
    // Only allow file upload in modes that support it
    const supportedModes = [
      "email assistant",
      "image summary",
      "pdf summary",
      "code debugger",
      "deep research",
      "meeting notes",
      "marketplace",
      "helpdesk",
      "helpdesk-chatbot",
      "presentation",
    ];

    if (selectedMode && !supportedModes.includes(selectedMode)) {
      console.warn(`File upload not supported in mode: ${selectedMode}`);
      return;
    }

    if (!fileInputRef.current) {
      console.error("File input ref is not initialized");
      return;
    }

    try {
      fileInputRef.current.click();
      console.log("File input click triggered successfully");
    } catch (error) {
      console.error("Error triggering file input click:", error);
    }
  };

  const handleMicrophoneClick = () => {
    if (!recognitionRef.current) {
      setSpeechError("Speech recognition not supported in your browser.");
      return;
    }

    // Stop any existing recognition first
    try {
      recognitionRef.current.stop();
    } catch (err) {
      // Ignore errors when stopping (it might not be running)
      console.log("Stop called when not running - ignoring");
    }

    // Reset state flags
    isListeningRef.current = false;
    isStoppingRef.current = false;

    // Small delay to ensure clean state
    setTimeout(() => {
      try {
        recognitionRef.current.start();
      } catch (err) {
        console.error("Error starting speech recognition:", err);
        // Provide more specific guidance based on the error
        if (err instanceof Error && err.message.includes("not-allowed")) {
          setSpeechError("Microphone access denied. Please click the microphone icon again and grant permission in the browser popup.");
        } else if (err instanceof Error && err.message.includes("audio-capture")) {
          setSpeechError("Microphone not available. Please check if another application is using your microphone.");
        } else {
          setSpeechError("Failed to start speech recognition. Please check microphone permissions and try again.");
        }
      }
    }, 100);
  };

  const removeFile = (index: number) => {
    uploadedFilesRef.current = uploadedFilesRef.current.filter((_, i) => i !== index);
    setUploadedFiles((prev) => prev.filter((_, i) => i !== index));
  };

  // Drag and drop handlers

  const handleDragOver = (e: React.DragEvent) => {
    e.preventDefault();

    e.stopPropagation();

    if (!disabled) {

      setIsDragging(true);

    }

  };

  const handleDragLeave = (e: React.DragEvent) => {
    e.preventDefault();

    e.stopPropagation();

    setIsDragging(false);

  };

  const handleDrop = async (e: React.DragEvent) => {
    e.preventDefault();

    e.stopPropagation();

    setIsDragging(false);

    if (disabled) {

      return;

    }

    const droppedFiles = Array.from(e.dataTransfer.files || []);

    await addFiles(droppedFiles);
  };

  return (

    <form

      onSubmit={handleSubmit}

      className="content-container"

      onDragOver={handleDragOver}

      onDragLeave={handleDragLeave}

      onDrop={handleDrop}

    >

      {/* File upload input (hidden) — multiple files, capped at MAX_FILES in addFiles */}
      <input
        ref={fileInputRef}
        type="file"
        multiple
        className="hidden"
        onChange={handleFileSelect}
        accept={
          selectedMode === "email assistant"
            ? ".eml,.msg"
            : selectedMode === "image summary" || hasVisionImageAttached
              ? ".png,.jpeg,.jpg,.webp,.gif"
              : selectedMode === "pdf summary"
                ? ".pdf"
                : selectedMode === "deep research"
                  ? ".pdf,.doc,.docx,.ppt,.pptx,.txt,.csv,.xls,.xlsx,.md,.markdown"
                  : selectedMode === "meeting notes"
                    ? ".txt,.doc,.docx,.pdf,.vtt,.srt"
                    : selectedMode === "code debugger"
                      ? ".py,.java,.ts,.tsx,.js,.jsx,.mjs,.cjs,.css,.scss,.sass,.less,.go,.rs,.rb,.php,.c,.cpp,.h,.hpp,.cs,.swift,.kt,.kts,.scala,.sh,.bash,.bat,.ps1,.dockerfile,.jsp,.jspf,.json,.xml,.yaml,.yml,.sql,.properties,.cfg,.ini,.env,.txt,.md,.markdown,.log"
                      : CHAT_FILE_ACCEPT
        }
        style={{ position: 'fixed', top: '-1000px', left: '-1000px' }}
      />

      {/* Uploaded files display */}
      {uploadedFiles.length > 0 && (
        <div className="mb-2 flex flex-wrap gap-2">
          {uploadedFiles.map((fileState, index) => (
            <div
              key={index}
              className={`flex items-center gap-2 px-2 py-1 rounded-md text-xs ${fileState.status === "success"
                ? "bg-green-100 dark:bg-green-900/20 border border-green-300 dark:border-green-700"
                : fileState.status === "error"
                  ? "bg-red-100 dark:bg-red-900/20 border border-red-300 dark:border-red-700"
                  : fileState.status === "uploading"
                    ? "bg-blue-100 dark:bg-blue-900/20 border border-blue-300 dark:border-blue-700"
                    : "bg-muted border border-border"
              }`}
            >
              {fileState.status === "uploading" && (
                <Loader2 className="h-3 w-3 animate-spin text-blue-600 dark:text-blue-400" />
              )}
              {fileState.status === "success" && (
                <span className="text-green-600 dark:text-green-400">✓</span>
              )}
              {fileState.status === "error" && (
                <span className="text-red-600 dark:text-red-400">✕</span>
              )}
              <span
                className="truncate max-w-[min(40vw,180px)] sm:max-w-[220px]"
                title={fileState.error || fileState.file.name}
              >
                {fileState.file.name}
              </span>
              {fileState.status === "error" && fileState.error && (
                <span className="text-red-600 dark:text-red-400 text-[10px] truncate max-w-[100px]">
                  {fileState.error}
                </span>
              )}
              <button
                type="button"
                onClick={() => removeFile(index)}
                className="text-muted-foreground hover:text-foreground ml-1"
                aria-label="Remove file"
              >
                <X className="h-3 w-3" />
              </button>
            </div>
          ))}
        </div>
      )}

      {spellAdvice && spellRange && spellBarEnabled && selectedMode !== "code debugger" && (
        <div
          className="mb-2 flex items-center gap-1.5 overflow-x-auto px-2"
          role="listbox"
          aria-label="Spelling suggestions"
        >
          <button
            type="button"
            role="option"
            onMouseDown={(e) => {
              e.preventDefault();
              rememberWord(spellAdvice.keep);
              setSpellAdvice(null);
              setSpellRange(null);
              textareaRef.current?.focus({ preventScroll: true });
            }}
            className="shrink-0 rounded-full border border-border px-3 py-1 text-sm text-muted-foreground hover:bg-muted"
            title="Keep what you typed"
          >
            “{spellAdvice.keep}”
          </button>
          {spellAdvice.suggestions.map((suggestion) => {
            const accepted = suggestion === spellAdvice.acceptOnSpace;
            return (
              <button
                key={suggestion}
                type="button"
                role="option"
                onMouseDown={(e) => {
                  e.preventDefault();
                  acceptSuggestion(suggestion);
                }}
                title={accepted ? "Press space to use this spelling" : "Use this spelling"}
                className={cn(
                  "shrink-0 rounded-full border px-3 py-1 text-sm transition-colors",
                  accepted
                    ? "border-primary/40 bg-primary/15 font-medium text-foreground"
                    : "border-transparent bg-muted text-foreground hover:bg-muted/80"
                )}
              >
                {suggestion}
              </button>
            );
          })}
        </div>
      )}

      <div
        className={cn(
          "relative flex items-end border transition-all duration-200 overflow-hidden min-w-0 chat-input-bg",
          isDragging ? "border-primary border-2 bg-primary/5" : "border-border"
        )}
        style={{
          borderRadius: "50px",
          backgroundColor: mounted && theme === "dark" ? "hsl(240 10% 6%)" : "#FFF",
          boxShadow: "0 4px 32px 0 rgba(128,102,255,0.25)"
        }}
      >
        <button
          id="tour-file-upload"
          type="button"
          onClick={handlePinClick}
          className="shrink-0 p-2.5 sm:p-3 lg:p-4 text-muted-foreground hover:text-foreground transition-colors"
          title="Upload file"
        >
          <Paperclip className="h-5 w-5" />
        </button>
        <textarea
          id="tour-chat-input"
          ref={textareaRef}
          value={message}
          onChange={(e) => {
            const newValue = e.target.value;

            if (newValue.length <= MAX_CHARACTERS) {
              setMessage(newValue);
              setCaret(e.target.selectionStart ?? newValue.length);
            }
          }}
          onSelect={(e) => setCaret(e.currentTarget.selectionStart ?? 0)}
          onKeyDown={(e) => {
            if (
              !e.nativeEvent.isComposing &&
              !e.metaKey &&
              !e.ctrlKey &&
              !e.altKey &&
              spellBarEnabled &&
              selectedMode !== "code debugger" &&
              !isListening
            ) {
              const pos = e.currentTarget.selectionStart ?? 0;
              const endPos = e.currentTarget.selectionEnd ?? 0;
              if (pos === endPos) {
                if (e.key === "Backspace" && undoSpellRef.current) {
                  const undo = undoSpellRef.current;
                  const expectedEnd = undo.start + undo.corrected.length + undo.delimiter.length;
                  if (
                    pos === expectedEnd &&
                    message.slice(undo.start, expectedEnd) === undo.corrected + undo.delimiter
                  ) {
                    e.preventDefault();
                    undoSpellRef.current = null;
                    rememberWord(undo.typed);
                    applySpellText(undo.start, expectedEnd, undo.typed);
                    setSpellAdvice(null);
                    setSpellRange(null);
                    return;
                  }
                  undoSpellRef.current = null;
                } else if (
                  e.key === " " ||
                  e.key === "." ||
                  e.key === "," ||
                  e.key === "!" ||
                  e.key === "?" ||
                  e.key === ";" ||
                  e.key === ":"
                ) {
                  const range = wordAtCaret(message, pos);
                  if (range && range.end === pos) {
                    const advice = peekSpellingAdvice(range.word, learnedRef.current);
                    if (advice?.acceptOnSpace) {
                      e.preventDefault();
                      undoSpellRef.current = {
                        start: range.start,
                        typed: range.word,
                        corrected: advice.acceptOnSpace,
                        delimiter: e.key,
                      };
                      applySpellText(range.start, range.end, advice.acceptOnSpace + e.key);
                      return;
                    }
                  }
                  undoSpellRef.current = null;
                } else if (e.key.length === 1) {
                  undoSpellRef.current = null;
                }
              }
            }

            if (e.key === "Enter" && !e.shiftKey) {
              if (disabled || sendDisabled) return;
              e.preventDefault();
              handleSubmit(e as any);
            }
          }}
          onPaste={async (e) => {
            undoSpellRef.current = null;
            // Check if files are being pasted
            const pastedFiles = Array.from(e.clipboardData.files || []);

            if (pastedFiles.length > 0) {
              e.preventDefault();

              await addFiles(pastedFiles);

              return;
            }

            // Handle text paste
            const pastedText = e.clipboardData.getData('text/plain');

            if (message.length + pastedText.length > MAX_CHARACTERS) {
              e.preventDefault();

              toast({
                title: "Character limit exceeded",
                description: `Pasted content exceeds the maximum character limit of ${MAX_CHARACTERS.toLocaleString()}.`,
                variant: "destructive",
              });
            }
          }}
          placeholder='Example : "Explain quantum computing in simple terms"'
          className="flex-1 min-w-0 bg-transparent border-0 outline-none text-foreground placeholder:text-muted-foreground py-2.5 sm:py-4 pr-2 sm:pr-4 text-sm sm:text-base resize-none whitespace-pre-wrap break-words overflow-y-auto"
          style={{
            minHeight: `${MIN_TEXTAREA_HEIGHT}px`,
            maxHeight: `${MAX_TEXTAREA_HEIGHT}px`,
            lineHeight: '1.5',
          }}
          disabled={disabled}
          maxLength={MAX_CHARACTERS}
          rows={1}
          lang="en"
          spellCheck={selectedMode !== "code debugger"}
          autoCorrect={selectedMode === "code debugger" ? "off" : "on"}
          autoCapitalize="sentences"
        />
        <div className="flex shrink-0 items-center gap-1 sm:gap-2 pr-1.5 sm:pr-3 py-1.5 sm:py-2">
          {/* 🎤 Microphone button for speech-to-text */}
          <button
            type="button"
            onClick={handleMicrophoneClick}
            disabled={disabled}
            title="Start voice input"
            className={cn(
              "flex-shrink-0 w-8 h-8 sm:w-9 sm:h-9 rounded-full flex items-center justify-center transition-all duration-200",
              isListening
                ? "bg-red-50 text-red-500 hover:bg-red-100 animate-pulse"
                : "bg-pink-50 text-pink-500 hover:bg-pink-100 hover:text-pink-700"
            )}
          >
            {isListening ? (
              <Pause className="h-4 w-4" />
            ) : (
              <Mic className="h-4 w-4" />
            )}
          </button>

          {/* ✨ Prompt Enhancement button — only shown when there is text and not in email assistant mode */}
          {message.trim() && selectedMode !== "email assistant" && (
            <button
              type="button"
              onClick={handleEnhance}
              disabled={isEnhancing || disabled}
              title="Enhance prompt with AI"
              className={cn(
                "flex-shrink-0 w-8 h-8 sm:w-9 sm:h-9 rounded-full flex items-center justify-center transition-all duration-200",
                isEnhancing
                  ? "bg-purple-100 text-purple-400 cursor-wait"
                  : "bg-purple-50 text-purple-500 hover:bg-purple-100 hover:text-purple-700"
              )}
            >
              {isEnhancing ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <Sparkles className="h-4 w-4" />
              )}
            </button>
          )}

          {/* Checkbox for additional functionality - hidden in helpdesk-chatbot mode */}
          {selectedMode !== "helpdesk-chatbot" && (
            <>
              {/*<div className="flex items-center gap-2">
                <ChatCheckbox label="Enable response" />
              </div>*/}
            </>
          )}

          <Button
            type="submit"
            variant="send"
            size="icon-lg"
            onMouseDown={(e) => e.preventDefault()}
            disabled={
              (!message.trim() &&
                uploadedFiles.filter((f) => f.status === "success").length ===
                0) ||
              disabled ||
              sendDisabled ||
              uploadedFiles.some((f) => f.status === "uploading")
            }
            className="h-9 w-9 sm:h-11 sm:w-11 disabled:opacity-100 shrink-0"
          >
            <Send className="h-4 w-4 sm:h-5 sm:w-5" />
          </Button>
        </div>
      </div>

      {/* Character count — fixed-height slot prevents layout jump when typing */}
      <div className="h-5 flex justify-end items-center px-4 shrink-0">
        {message.trim().length > 0 && (
          <span className={cn(
            "text-xs",
            message.length > MAX_CHARACTERS * 0.9 ? "text-red-400" : "text-muted-foreground"
          )}>
            {message.length.toLocaleString()} / {MAX_CHARACTERS.toLocaleString()}
          </span>
        )}
      </div>

      {/* Speech error message */}
      {speechError && (
        <div className="px-4 pt-1">
          <span className="text-xs text-red-400">
            {speechError}
          </span>
        </div>
      )}

      {/* SummaryDialog is handled in WelcomeScreen when chat API returns command */}

    </form>

  );

}