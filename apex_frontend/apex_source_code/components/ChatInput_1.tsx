"use client";

import { ChatCheckbox } from "@/components/ChatCheckbox";

declare global {
  interface Window {
    SpeechRecognition?: any;
    webkitSpeechRecognition?: any;
  }
}

import { useRef, useState, useEffect, useCallback } from "react";

import { useTheme } from "next-themes";

import { cn } from "@/lib/utils";

import { Button } from "@/components/ui/button";

import { Paperclip, Send, Loader2, X, Sparkles, Mic, StopCircle, Pause, Play, Check } from "lucide-react";

import { getLoginIdSync as getLoginId, getSessionId } from "@/lib/api-client-helpers";

import { getJWTToken } from "@/lib/api-client";

import {
  CHAT_FILE_ACCEPT,
  CHAT_ALLOWED_TYPES_LABEL,
  isChatAttachmentAllowed,
  isVisionImageFilename,
} from "@/lib/allowed-uploads";

import { useToast } from "@/hooks/use-toast";

import { CHAT_MAX_ATTACHMENTS_PER_MESSAGE } from "@/lib/long-paste-as-document";

import { getChatConfig } from "@/lib/config";

// SummaryDialog is handled in WelcomeScreen when chat API returns command

interface ChatInputProps {

 onSendMessage?: (message: string, files?: File[], sessionId?: string, hint?: string | null) => void;

 onCheck?: (message: string) => void; // Callback when Check button is clicked

 disabled?: boolean;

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
 sessionId,
 selectedMode,
 onModeChange,
 detailedAnswer: detailedAnswerProp,
 onDetailedAnswerChange,
 suggestedPrompt,
 onEnhancedPrompt,
}: ChatInputProps) {

 const { theme } = useTheme();

 const [mounted, setMounted] = useState(false);

 const [message, setMessage] = useState("");
 const [isEnhancing, setIsEnhancing] = useState(false);
 const [isListening, setIsListening] = useState(false);
 const [isPaused, setIsPaused] = useState(false);
 const [speechError, setSpeechError] = useState<string | null>(null);

 const [uploadedFiles, setUploadedFiles] = useState<FileUploadState[]>([]);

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

 const recognitionRef = useRef<any>(null);
 const isListeningRef = useRef(false);
 const isPausedRef = useRef(false);
 const isStoppingRef = useRef(false);
 const pausedTranscriptRef = useRef("");
 const recognitionStateRef = useRef<{
   isActive: boolean;
   lastTranscript: string;
   timestamp: number;
 }>({
   isActive: false,
   lastTranscript: "",
   timestamp: 0,
 });

 const isGeneratingRef = useRef(false);

 const { toast } = useToast();

 const hasVisionImageAttached = uploadedFiles.some((s) =>
  isVisionImageFilename(s.file.name)
 );



 useEffect(() => {

   setMounted(true);

 }, []);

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
     setIsPaused(false);
     isPausedRef.current = false;
     setSpeechError(null);
     isStoppingRef.current = false; // Reset stopping flag when starting

     // Track recognition state for better continuity
     recognitionStateRef.current = {
       isActive: true,
       lastTranscript: message,
       timestamp: Date.now(),
     };

     // If we're resuming from pause, restore the paused transcript
     if (pausedTranscriptRef.current) {
       setMessage(pausedTranscriptRef.current);
       pausedTranscriptRef.current = "";
     }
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
     console.log("Speech recognition ended. isPaused:", isPausedRef.current, "isListening:", isListeningRef.current, "isStopping:", isStoppingRef.current);

     // Update recognition state
     recognitionStateRef.current = {
       ...recognitionStateRef.current,
       isActive: false,
       timestamp: Date.now(),
     };

     // Only set isListening to false if we're not paused (i.e., not intentionally stopping for pause)
     if (!isPausedRef.current) {
       setIsListening(false);
       isListeningRef.current = false;
     }

     // Auto-restart if we want continuous listening and not paused
     // Note: isListeningRef.current is already false at this point, so we check the ref values
     // Only restart if we're not paused AND not intentionally stopping
     if (!isPausedRef.current && !isStoppingRef.current) {
       try {
         recognitionRef.current?.start();
       } catch (err) {
         console.error("Error auto-restarting speech recognition:", err);
       }
     }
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

       // Update recognition state with the latest transcript
       recognitionStateRef.current = {
         ...recognitionStateRef.current,
         lastTranscript: newMessage,
         timestamp: Date.now(),
       };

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
    if (suggestedPrompt) {
      setMessage(suggestedPrompt);
      setTimeout(() => textareaRef.current?.focus(), 50);
    } else {
      // Clear the message when suggestedPrompt is empty or undefined
      setMessage("");
    }
  }, [suggestedPrompt]);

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
        const data = await res.json() as { success: boolean; enhanced?: string };
        if (data.success && data.enhanced && data.enhanced !== message) {
          setMessage(data.enhanced);
          setTimeout(() => textareaRef.current?.focus(), 50);
        }
      } else {
        toast({ title: 'Enhancement failed', description: 'We are currently experiencing heavy traffic. Please wait a moment and try again.', variant: 'destructive' });
      }
    } catch {
      toast({ title: 'Enhancement failed', description: 'We are currently experiencing heavy traffic. Please wait a moment and try again.', variant: 'destructive' });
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
      return;
    }

     // Validate file upload for image summary mode
     if (selectedMode === "image summary" && successfulFiles.length === 0) {
      toast({
        title: "File upload required",
        description: "Please upload an image file to generate a summary.",
        variant: "destructive",
      });
      return;
    }

    if ((message.trim() || successfulFiles.length > 0) && !disabled) {

      const hasFiles = successfulFiles.length > 0;

      const hasMessage = message.trim().length > 0;

   

   // Determine hint based on selected mode

   let hint: string | null = null;

   let messageToSend = message.trim();

   if (selectedMode === "email assistant") {

    hint = "CONTROL_KEY-dialog_002|tone-Formal|style-Concise|attributes-Clarity,Organization,Professionalism|purpose-Informational/Update|audience-Colleague/Peer|format-Text-only";

   } else if (selectedMode === "image summary") {

    hint = "image summary";

   } else if (selectedMode === "pdf summary") {

    hint = "pdf summary";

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

    setMessage("");

    setUploadedFiles([]);

    if (fileInputRef.current) {

     fileInputRef.current.value = "";

    }

    return;

   }

   // For meeting notes mode, don't show dialog even if input is blank

   // Just send with hint if files are attached (or if message is provided)

   if (selectedMode === "meeting notes" && hasFiles) {
    // console.log('*****************hint************',hint)

    onSendMessage?.(messageToSend, successfulFiles, sessionId || undefined, hint);

    setMessage("");

    setUploadedFiles([]);

    if (fileInputRef.current) {

     fileInputRef.current.value = "";

    }

    // Don't reset mode - keep selected bubble visible

    return;

   }

   

  // Send message - dialog will open automatically when chat API returns command in response

  // The command detection is handled in WelcomeScreen during streaming

  onSendMessage?.(messageToSend, successfulFiles, sessionId || undefined, hint);

  setMessage("");

  setUploadedFiles([]);

  if (fileInputRef.current) {

  fileInputRef.current.value = "";

  }

  // Don't reset mode - keep selected bubble visible

  }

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
   selectedMode === "pdf summary";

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

  let atLimit = false;

  setUploadedFiles((prev) => {

   if (prev.length >= MAX_FILES) {

    atLimit = true;

    return prev;

   }

   return [...prev, { file, status: "pending" as const }];

  });

  if (atLimit) {

   toast({

    title: "File limit reached",

    description: `You can upload up to ${MAX_FILES} files per message. Please remove a file first.`,

    variant: "destructive",

   });

   return false;

  }

  

  // Upload the file

  await uploadSingleFile(file);

  return true;

 };



 const handleFileSelect = async (e: React.ChangeEvent<HTMLInputElement>) => {

  const files = Array.from(e.target.files || []);

  const skipAttachmentMix =
   selectedMode === "email assistant" ||
   selectedMode === "image summary" ||
   selectedMode === "pdf summary";

  if (!skipAttachmentMix) {

   const batchErr = attachmentBatchMixError(uploadedFiles, files);

   if (batchErr) {

    toast({

     title: "Invalid attachments",

     description: batchErr,

     variant: "destructive",

    });

    if (fileInputRef.current) {

     fileInputRef.current.value = "";

    }

    return;

   }

  }

  

  // Process all selected files (limit enforced inside processFile via functional state)

  for (const file of files) {

   const ok = await processFile(file);

   if (!ok) break;

  }

  

  // Clear the input

  if (fileInputRef.current) {

   fileInputRef.current.value = "";

  }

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

    const errorData = await response.json();

    throw new Error(errorData.message || 'Upload failed');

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

   const errorMessage =

    "We are currently experiencing heavy traffic. Please wait a moment and try again.";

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

   fileInputRef.current?.click();

 };

 const handleMicrophoneClick = () => {
   if (!recognitionRef.current) {
     setSpeechError("Speech recognition not supported in your browser.");
     return;
   }

   if (isPausedRef.current) {
     // Resume from pause - need to restart recognition
     setIsPaused(false);
     isPausedRef.current = false;
     setSpeechError(null);

     // Restore the transcript state before starting
     const storedTranscript = pausedTranscriptRef.current;
     if (storedTranscript) {
       setMessage(storedTranscript);
     }

     // Update recognition state to indicate resume
     recognitionStateRef.current = {
       ...recognitionStateRef.current,
       isActive: true,
       lastTranscript: storedTranscript || message,
       timestamp: Date.now(),
     };

     // Start listening again
     try {
       recognitionRef.current.start();
     } catch (err) {
       console.error("Error resuming speech recognition:", err);
       setSpeechError("Failed to resume speech recognition.");
     }
   } else if (isListeningRef.current) {
     // Pause the recognition
     setIsPaused(true);
     isPausedRef.current = true;
     setSpeechError(null);
     isStoppingRef.current = true; // Set stopping flag before stopping

     // Store the complete transcript state before pausing
     pausedTranscriptRef.current = message;

     // Update recognition state to indicate pause
     recognitionStateRef.current = {
       ...recognitionStateRef.current,
       isActive: false,
       lastTranscript: message,
       timestamp: Date.now(),
     };

     try {
       recognitionRef.current.stop();
     } catch (err) {
       console.error("Error pausing speech recognition:", err);
       setSpeechError("Failed to pause speech recognition.");
     }
   } else {
     // Start new recognition
     // Stop any existing recognition first
     try {
       recognitionRef.current.stop();
     } catch (err) {
       // Ignore errors when stopping (it might not be running)
       console.log("Stop called when not running - ignoring");
     }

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
   }
 };

 const removeFile = (index: number) => {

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

  if (droppedFiles.length > 0) {

   const skipAttachmentMix =
    selectedMode === "email assistant" ||
    selectedMode === "image summary" ||
    selectedMode === "pdf summary";

   if (!skipAttachmentMix) {

    const batchErr = attachmentBatchMixError(uploadedFiles, droppedFiles);

    if (batchErr) {

     toast({

      title: "Invalid attachments",

      description: batchErr,

      variant: "destructive",

     });

     return;

    }

   }

   // Process all dropped files (limit enforced in processFile)

   for (const file of droppedFiles) {

    const ok = await processFile(file);

    if (!ok) break;

   }

  }

 };



 return (

  <form 

   onSubmit={handleSubmit} 

   className="w-full max-w-[95%] sm:max-w-[85%] lg:max-w-[68%] mx-auto"

   onDragOver={handleDragOver}

   onDragLeave={handleDragLeave}

   onDrop={handleDrop}

  >

   {/* File upload input (hidden) — multiple files allowed up to MAX_FILES */}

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

       : selectedMode === "meeting notes"

       ? ".txt,.doc,.docx,.pdf,.vtt,.srt"

       : CHAT_FILE_ACCEPT

     }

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

        className="truncate max-w-[150px]"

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

   <div

    className={`relative flex items-center border transition-all duration-200 overflow-hidden ${

     isDragging

      ? 'border-primary border-2 bg-primary/5'

      : 'border-border'

    }`}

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

     className="p-4 text-muted-foreground hover:text-foreground transition-colors"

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

      }

     }}

     onKeyDown={(e) => {

      if (e.key === "Enter" && !e.shiftKey) {

       e.preventDefault();

       handleSubmit(e as any);

      }

     }}

     onPaste={async (e) => {

      // Check if files are being pasted

      const pastedFiles = Array.from(e.clipboardData.files || []);

      if (pastedFiles.length > 0) {

       e.preventDefault();

       const skipAttachmentMix =
        selectedMode === "email assistant" ||
        selectedMode === "image summary" ||
        selectedMode === "pdf summary";

       if (!skipAttachmentMix) {

        const batchErr = attachmentBatchMixError(uploadedFiles, pastedFiles);

        if (batchErr) {

         toast({

          title: "Invalid attachments",

          description: batchErr,

          variant: "destructive",

         });

         return;

        }

       }

       // Process all pasted files (limit enforced in processFile)

       for (const file of pastedFiles) {

        const ok = await processFile(file);

        if (!ok) break;

       }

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

     className="flex-1 bg-transparent border-0 outline-none text-foreground placeholder:text-muted-foreground py-4 pr-4 text-base resize-none whitespace-pre-wrap break-words overflow-y-auto"

     style={{

      minHeight: `${MIN_TEXTAREA_HEIGHT}px`,

      maxHeight: `${MAX_TEXTAREA_HEIGHT}px`,

      lineHeight: '1.5',

     }}

     disabled={disabled}

     maxLength={MAX_CHARACTERS}

     rows={1}

    />

    <div className="flex items-center gap-2 pr-3 py-4">

     {/* 🎤 Microphone button for speech-to-text */}
     <button
       type="button"
       onClick={handleMicrophoneClick}
       disabled={disabled}
       title={
         isListening
           ? isPaused
             ? "Resume listening"
             : "Pause listening"
           : "Start voice input"
       }
       className={cn(
         "flex-shrink-0 w-9 h-9 rounded-full flex items-center justify-center transition-all duration-200",
         isListening && !isPaused
           ? "bg-red-50 text-red-500 hover:bg-red-100 animate-pulse"
           : "bg-pink-50 text-pink-500 hover:bg-pink-100 hover:text-pink-700"
       )}
     >
       {isListening ? (
         isPaused ? (
           <Play className="h-4 w-4" />
         ) : (
           <Pause className="h-4 w-4" />
         )
       ) : (
         <Mic className="h-4 w-4" />
       )}
     </button>

     {/* ✨ Prompt Enhancement button — only shown when there is text */}
     {message.trim() && (
      <button
       type="button"
       onClick={handleEnhance}
       disabled={isEnhancing || disabled}
       title="Enhance prompt with AI"
       className={cn(
        "flex-shrink-0 w-9 h-9 rounded-full flex items-center justify-center transition-all duration-200",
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

         {/* Check button for dual LLM response */}
          {/*<button
           type="button"
           onClick={() => onCheck?.(message)}
           disabled={disabled || !message.trim()}
           title="Compare responses from two LLMs"
           className={cn(
             "flex-shrink-0 w-9 h-9 rounded-full flex items-center justify-center transition-all duration-200",
             "bg-indigo-50 text-indigo-500 hover:bg-indigo-100 hover:text-indigo-700"
           )}
         >
           <Check className="h-4 w-4" />
         </button>*/}
       </>
     )}

     <Button

      type="submit"

      variant="send"

      size="icon-lg"

      disabled={

       (!message.trim() &&

        uploadedFiles.filter((f) => f.status === "success").length ===

        0) ||

       disabled ||

       uploadedFiles.some((f) => f.status === "uploading")

      }

      className="disabled:opacity-100"

     >

      <Send className="h-5 w-5" />

     </Button>

    </div>

   </div>

   

   {/* Character count — shown below input when user has typed */}
   {message.trim().length > 0 && (
    <div className="flex justify-end px-4 pt-1 pb-0.5">
     <span className={cn(
      "text-xs",
      message.length > MAX_CHARACTERS * 0.9 ? "text-red-400" : "text-muted-foreground"
     )}>
      {message.length.toLocaleString()} / {MAX_CHARACTERS.toLocaleString()}
     </span>
    </div>
   )}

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