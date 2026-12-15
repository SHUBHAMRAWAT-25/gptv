"use client";

import { useState, useRef, useCallback, useEffect } from "react";

// ── Public types ──────────────────────────────────────────────────────────────

export type SpeechStatus = "idle" | "loading" | "playing" | "paused";

export interface UseSpeechReturn {
  status: SpeechStatus;
  currentTime: number;
  totalDuration: number;
  play: (text: string, speed?: number) => void;
  pause: () => void;
  resume: () => void;
  stop: () => void;
  seekBy: (deltaSec: number) => void;
  setSpeed: (speed: number) => void;
}

// ── Module-level singleton ────────────────────────────────────────────────────
// Stops whichever audio is currently playing before a new one starts.

let stopActiveSpeech: (() => void) | null = null;

// ── Helpers ───────────────────────────────────────────────────────────────────

export function formatTime(sec: number): string {
  const s = Math.max(0, Math.floor(sec));
  return `${Math.floor(s / 60)}:${(s % 60).toString().padStart(2, "0")}`;
}

// ── Hook ──────────────────────────────────────────────────────────────────────

export function useSpeech(): UseSpeechReturn {
  const [status, setStatus] = useState<SpeechStatus>("idle");
  const [currentTime, setCurrentTime] = useState(0);
  const [totalDuration, setTotalDuration] = useState(0);
  const [speed, setSpeedValue] = useState(1);

  // The live Audio element for the current TTS audio
  const audioRef = useRef<HTMLAudioElement | null>(null);
  // Blob URL so we can revoke it on cleanup
  const blobUrlRef = useRef<string | null>(null);
  // AbortController for in-flight fetch
  const abortRef = useRef<AbortController | null>(null);

  /** Tear down everything: pause audio, revoke blob, abort fetch. */
  const destroy = useCallback(() => {
    abortRef.current?.abort();
    abortRef.current = null;

    if (audioRef.current) {
      audioRef.current.pause();
      audioRef.current.src = "";
      audioRef.current.load();
      audioRef.current = null;
    }

    if (blobUrlRef.current) {
      URL.revokeObjectURL(blobUrlRef.current);
      blobUrlRef.current = null;
    }
  }, []);

  const stop = useCallback(() => {
    destroy();
    setStatus("idle");
    setCurrentTime(0);
    setTotalDuration(0);
    if (stopActiveSpeech) stopActiveSpeech = null;
  }, [destroy]);

  const play = useCallback(
    async (text: string, speedOverride?: number) => {
      // Pause any other instance that is currently active
      stopActiveSpeech?.();

      // Register our stop as the global active stopper
      stopActiveSpeech = stop;

      destroy();
      setStatus("loading");
      setCurrentTime(0);
      setTotalDuration(0);

      const controller = new AbortController();
      abortRef.current = controller;

      try {
        const res = await fetch("/api/tts", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ text, speed: speedOverride ?? speed }),
          signal: controller.signal,
        });

        if (!res.ok) throw new Error(`TTS error ${res.status}`);

        const blob = await res.blob();
        if (controller.signal.aborted) return;

        const url = URL.createObjectURL(blob);
        blobUrlRef.current = url;

        const audio = new Audio(url);
        audioRef.current = audio;

        // Sync currentTime and duration into React state
        audio.addEventListener("loadedmetadata", () => {
          setTotalDuration(audio.duration);
        });
        audio.addEventListener("timeupdate", () => {
          setCurrentTime(audio.currentTime);
        });
        audio.addEventListener("ended", () => {
          setStatus("idle");
          setCurrentTime(0);
          stopActiveSpeech = null;
        });
        audio.addEventListener("error", () => {
          setStatus("idle");
          stopActiveSpeech = null;
        });

        await audio.play();
        setStatus("playing");
      } catch (err: unknown) {
        if (err instanceof DOMException && err.name === "AbortError") return;
        console.error("[useSpeech] play error:", err);
        setStatus("idle");
        stopActiveSpeech = null;
      }
    },
    [destroy, stop, speed]
  );

  const setSpeed = useCallback((newSpeed: number) => {
    setSpeedValue(newSpeed);
    // Update speed of currently playing audio
    if (audioRef.current) {
      audioRef.current.playbackRate = newSpeed;
    }
  }, []);

  const pause = useCallback(() => {
    if (!audioRef.current || status !== "playing") return;
    audioRef.current.pause();
    setStatus("paused");
  }, [status]);

  const resume = useCallback(() => {
    if (!audioRef.current || status !== "paused") return;
    audioRef.current.play();
    setStatus("playing");
  }, [status]);

  const seekBy = useCallback((deltaSec: number) => {
    const audio = audioRef.current;
    if (!audio) return;
    audio.currentTime = Math.max(0, Math.min(audio.duration || 0, audio.currentTime + deltaSec));
  }, []);

  // Cleanup when the component unmounts
  useEffect(() => {
    return () => {
      destroy();
      if (stopActiveSpeech === stop) stopActiveSpeech = null;
    };
  }, [destroy, stop]);

  return { status, currentTime, totalDuration, play, pause, resume, stop, seekBy, setSpeed };
}
