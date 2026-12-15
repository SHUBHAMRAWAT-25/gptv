"use client";

import { useState, useRef, useCallback, useEffect } from "react";

export type SpeechToTextStatus = "idle" | "listening" | "processing" | "error";

export interface UseSpeechToTextReturn {
  status: SpeechToTextStatus;
  isListening: boolean;
  error: string | null;
  startListening: () => void;
  stopListening: () => void;
  toggleListening: () => void;
  setTranscript: (transcript: string) => void;
}

declare global {
  interface Window {
    SpeechRecognition?: any;
    webkitSpeechRecognition?: any;
  }
}

export function useSpeechToText(): UseSpeechToTextReturn {
  const [status, setStatus] = useState<SpeechToTextStatus>("idle");
  const [error, setError] = useState<string | null>(null);
  const [isListeningState, setIsListeningState] = useState(false);

  const recognitionRef = useRef<any>(null);
  const isListeningRef = useRef(false);
  const transcriptRef = useRef("");

  // Check if browser supports speech recognition
  const isSpeechRecognitionSupported = typeof (globalThis as any).window !== "undefined" &&
    ((globalThis as any).window.SpeechRecognition !== undefined ||
     (globalThis as any).window.webkitSpeechRecognition !== undefined);

  const createRecognition = useCallback(() => {
    if (!isSpeechRecognitionSupported || typeof (globalThis as any).window === "undefined") {
      return null;
    }

    const windowObj = (globalThis as any).window;
    const SpeechRecognitionClass = windowObj.SpeechRecognition || windowObj.webkitSpeechRecognition;
    if (!SpeechRecognitionClass) {
      return null;
    }

    const recognition = new SpeechRecognitionClass();

    recognition.continuous = true;
    recognition.interimResults = true;
    recognition.lang = "en-US";

    recognition.onstart = () => {
      setStatus("listening");
      setIsListeningState(true);
      isListeningRef.current = true;
      setError(null);
    };

    recognition.onerror = (event: any) => {
      console.error("Speech recognition error:", event.error);
      setStatus("error");
      setIsListeningState(false);
      isListeningRef.current = false;

      let errorMessage = "Speech recognition error";
      if (event.error === "not-allowed") {
        errorMessage = "Microphone access denied. Please enable microphone permission.";
      } else if (event.error === "no-speech") {
        errorMessage = "No speech detected. Please speak clearly.";
      } else if (event.error === "audio-capture") {
        errorMessage = "Microphone not available. Please check your microphone settings.";
      } else if (event.error === "network") {
        errorMessage = "Network error. Please check your connection.";
      }

      setError(errorMessage);
    };

    recognition.onend = () => {
      if (isListeningRef.current) {
        // Automatically restart if we're still supposed to be listening
        recognition.start();
      } else {
        setStatus("idle");
        setIsListeningState(false);
      }
    };

    recognition.onresult = (event: any) => {
      let interimTranscript = "";
      let finalTranscript = "";

      for (let i = 0; i < event.results.length; i++) {
        const result = event.results[i];
        if (result.isFinal) {
          finalTranscript += result[0].transcript;
        } else {
          interimTranscript += result[0].transcript;
        }
      }

      // Update the transcript reference
      transcriptRef.current = finalTranscript;
    };

    return recognition;
  }, [isSpeechRecognitionSupported]);

  const startListening = useCallback(() => {
    if (!isSpeechRecognitionSupported) {
      setError("Speech recognition is not supported in your browser.");
      setStatus("error");
      return;
    }

    if (isListeningRef.current) {
      return; // Already listening
    }

    try {
      // Create or reuse recognition instance
      if (!recognitionRef.current) {
        recognitionRef.current = createRecognition();
      }

      if (recognitionRef.current) {
        recognitionRef.current.start();
      }
    } catch (err) {
      console.error("Error starting speech recognition:", err);
      setStatus("error");
      setError("Failed to start speech recognition. Please check microphone permissions.");
    }
  }, [createRecognition, isSpeechRecognitionSupported]);

  const stopListening = useCallback(() => {
    if (recognitionRef.current && isListeningRef.current) {
      recognitionRef.current.stop();
      isListeningRef.current = false;
    }
  }, []);

  const toggleListening = useCallback(() => {
    if (isListeningRef.current) {
      stopListening();
    } else {
      startListening();
    }
  }, [startListening, stopListening]);

  const setTranscript = useCallback((transcript: string) => {
    transcriptRef.current = transcript;
  }, []);

  // Cleanup on unmount
  useEffect(() => {
    return () => {
      if (recognitionRef.current) {
        recognitionRef.current.stop();
      }
    };
  }, []);

  return {
    status,
    isListening: isListeningRef.current,
    error,
    startListening,
    stopListening,
    toggleListening,
    setTranscript,
  };
}