"use client";

import { useState, useRef, useEffect, useMemo } from "react";
import { Play, Pause, X, Volume2 } from "lucide-react";
import { Button } from "@/components/ui/button";

interface SpeechPlayerProps {
  text: string;
  messageId: string;
}

export function SpeechPlayer({ text, messageId }: SpeechPlayerProps) {
  const [isPlaying, setIsPlaying] = useState(false);
  const [progress, setProgress] = useState(0);
  const [currentTime, setCurrentTime] = useState(0);
  const [duration, setDuration] = useState(10);
  const [isExpanded, setIsExpanded] = useState(false);
  const [textToSpeak, setTextToSpeak] = useState<string>("");
  const isPausedRef = useRef(false);

  const synth = useRef<SpeechSynthesis | null>(null);
  const utteranceRef = useRef<SpeechSynthesisUtterance | null>(null);
  const timerRef = useRef<number | null>(null);
  const progressIntervalRef = useRef<number | any>(null);
  const startTimeRef = useRef<number>(0);
  const elapsedRef = useRef<number>(0);

  // Strip HTML tags from text for speech synthesis
  const stripHtml = (html: string): string => {
    if (!html) return "";
    const tmp = document.createElement("DIV");
    tmp.innerHTML = html;
    return tmp.textContent || tmp.innerText || "";
  };

  // Pre-calculate words and their positions for seeking
  const processedText = useMemo(() => {
    const plainText = stripHtml(text);
    const words = plainText.trim().split(/\s+/);
    return { plainText, words };
  }, [text]);

  useEffect(() => {
    if (typeof window !== "undefined") {
      synth.current = window.speechSynthesis;
    }
    return () => {
      if (synth.current) {
        synth.current.cancel();
      }
      if (timerRef.current) {
        clearInterval(timerRef.current);
      }
      if (progressIntervalRef.current) {
        clearInterval(progressIntervalRef.current);
      }
    };
  }, []);

  const calculateDuration = (wordCount: number): number => {
    const wordsPerMinute = 150;
    const calculatedDuration = (wordCount / wordsPerMinute) * 60;
    return Math.max(10, Math.min(calculatedDuration, 60));
  };

  const getWordsForTime = (time: number, totalDuration: number, totalWords: number): number => {
    if (totalDuration <= 0) return 0;
    return Math.floor((time / totalDuration) * totalWords);
  };

  const startPlayback = (startTime: number = 0) => {
    if (!synth.current || !text || text.trim() === "") {
      console.log("SpeechPlayer: No text or synth available");
      return;
    }

    const { plainText, words } = processedText;
    console.log("SpeechPlayer: Starting playback with text:", plainText.substring(0, 100) + "...");

    if (!plainText || plainText.trim() === "") {
      console.log("SpeechPlayer: No plain text after stripping HTML");
      return;
    }

    // Calculate total duration first
    const totalDuration = calculateDuration(words.length);
    
    // Stop playback but don't reset currentTime yet - we'll set it below
    stopPlayback(false);
    
    // Set duration first so progress calculations work correctly
    setDuration(totalDuration);
    
    // Set currentTime immediately to the target time
    setCurrentTime(startTime);
    setProgress((startTime / totalDuration) * 100);

    // Calculate how many words to skip based on start time
    const wordsToSkip = getWordsForTime(startTime, totalDuration, words.length);

    // Get remaining text starting from the calculated word position
    const remainingWords = words.slice(wordsToSkip);
    const textToSpeak = remainingWords.join(" ");
    setTextToSpeak(textToSpeak);

    console.log(`SpeechPlayer: Skipping ${wordsToSkip} words, starting from time ${startTime}s`);

    const utterance = new SpeechSynthesisUtterance(textToSpeak);
    utteranceRef.current = utterance;

    // Set language and voice
    utterance.lang = "en-US";
    utterance.rate = 1.0;
    utterance.pitch = 1.0;

    const voices = synth.current.getVoices();
    if (voices.length > 0) {
      utterance.voice = voices[0];
      console.log("SpeechPlayer: Using voice:", voices[0].name);
    }

    utterance.onstart = () => {
      console.log("SpeechPlayer: Started playing");
      setIsPlaying(true);
      setCurrentTime(startTime);
      startTimeRef.current = Date.now() - (startTime * 1000);

      progressIntervalRef.current = window.setInterval(() => {
        const elapsed = (Date.now() - startTimeRef.current) / 1000;
        const newTime = Math.min(elapsed, totalDuration);
        const newProgress = (newTime / totalDuration) * 100;

        setCurrentTime(newTime);
        setProgress(newProgress);

        if (newTime >= totalDuration) {
          stopPlayback();
        }
      }, 100);
    };

    utterance.onend = () => {
      console.log("SpeechPlayer: Finished playing");
      // Only reset time if we're not paused
      if (!isPausedRef.current) {
        stopPlayback();
      }
    };

    utterance.onerror = (e) => {
      console.error("SpeechPlayer: Error:", e);
      // Only reset time if we're not paused
      if (!isPausedRef.current) {
        stopPlayback();
      }
    };

    try {
      synth.current.speak(utterance);
      console.log("SpeechPlayer: speak() called successfully");
    } catch (error) {
      console.error("SpeechPlayer: Error calling speak():", error);
    }
  };

  const stopPlayback = (resetTime: boolean = true) => {
    if (synth.current) {
      synth.current.cancel();
    }
    if (timerRef.current) {
      clearInterval(timerRef.current);
      timerRef.current = null;
    }
    if (progressIntervalRef.current) {
      clearInterval(progressIntervalRef.current);
      progressIntervalRef.current = null;
    }
    setIsPlaying(false);
    if (resetTime) {
      setProgress(0);
      setCurrentTime(0);
      elapsedRef.current = 0;
      isPausedRef.current = false;
    } else {
      // Update elapsedRef with current time when not resetting
      elapsedRef.current = currentTime;
    }
  };

  const handleForward = () => {
    // Skip forward 10 seconds from current position
    const newTime = Math.min(currentTime + 10, duration);
    // Update time and progress immediately
    setCurrentTime(newTime);
    setProgress((newTime / duration) * 100);
    // Resume playback from new position if it was playing
    if (isPlaying) {
      startPlayback(newTime);
    }
  };

  const handleRewind = () => {
    // Skip backward 10 seconds from current position
    const newTime = Math.max(currentTime - 10, 0);
    // Update time and progress immediately
    setCurrentTime(newTime);
    setProgress((newTime / duration) * 100);
    // Resume playback from new position if it was playing
    if (isPlaying) {
      startPlayback(newTime);
    }
  };

  const handleSeek = (e: React.ChangeEvent<HTMLInputElement>) => {
    const newProgress = parseFloat(e.target.value);
    const newTime = (newProgress / 100) * duration;
    setCurrentTime(newTime);
    setProgress(newProgress);

    if (isPlaying) {
      stopPlayback(false);
      startPlayback(newTime);
    }
  };

  const formatTime = (seconds: number): string => {
    if (isNaN(seconds) || seconds < 0) return "0:00";
    const mins = Math.floor(seconds / 60);
    const secs = Math.floor(seconds % 60);
    return `${mins}:${secs.toString().padStart(2, "0")}`;
  };

  const handleCancel = () => {
    stopPlayback();
    setIsExpanded(false);
  };

  const handleToggle = () => {
    if (isExpanded) {
      // If already expanded, hide and stop
      stopPlayback();
      setIsExpanded(false);
    } else {
      // If not expanded, show and start playing
      startPlayback(0);
      setIsExpanded(true);
    }
  };

  const handlePause = () => {
    // Pause the speech without resetting time
    isPausedRef.current = true;
    if (synth.current) {
      synth.current.cancel();
    }
    if (progressIntervalRef.current) {
      clearInterval(progressIntervalRef.current);
      progressIntervalRef.current = null;
    }
    // Save the elapsed time before clearing
    elapsedRef.current = currentTime;
    setIsPlaying(false);
  };

  const handlePlay = () => {
    // Resume playback from the saved elapsed time
    startPlayback(elapsedRef.current);
  };

  return (
    <div className="flex items-center gap-2">
      <Button
        variant="ghost"
        size="icon"
        className="h-7 w-7 rounded-full transition-colors"
        onClick={handleToggle}
        title={isExpanded ? "Close speech player" : "Speak"}
      >
        <Volume2 className="h-3.5 w-3.5" />
      </Button>
      
      {isExpanded && (
        <div className="flex items-center gap-2 bg-muted/30 px-2 py-1 rounded-lg border border-border/50 animate-in fade-in slide-in-from-top-2 duration-200">
          <Button
            variant="ghost"
            size="icon"
            className="h-6 w-6 rounded-full bg-background hover:bg-accent hover:text-accent-foreground active:bg-primary active:text-primary-foreground"
            onClick={handleRewind}
            title="Rewind 10 seconds"
          >
            <span className="text-[10px] font-medium">10s</span>
          </Button>
          
          <Button
            variant="default"
            size="icon"
            className="h-6 w-6 bg-primary hover:bg-primary/90 text-primary-foreground rounded-full"
            onClick={isPlaying ? handlePause : handlePlay}
          >
            {isPlaying ? (
              <Pause className="h-3 w-3" />
            ) : (
              <Play className="h-3 w-3" />
            )}
          </Button>
          
          <Button
            variant="ghost"
            size="icon"
            className="h-6 w-6 rounded-full bg-background hover:bg-accent hover:text-accent-foreground active:bg-primary active:text-primary-foreground"
            onClick={handleForward}
            title="Forward 10 seconds"
          >
            <span className="text-[10px] font-medium">10s</span>
          </Button>

          <div className="flex items-center gap-2 flex-1 min-w-0">
            <span className="text-xs text-muted-foreground font-mono w-10 text-center">
              {formatTime(currentTime)}
            </span>

            {/* Progress bar with filling animation */}
            <div className="flex-1 min-w-0 h-1 bg-muted rounded-lg overflow-hidden relative">
              <div
                className="absolute top-0 left-0 h-full bg-primary transition-all duration-100 ease-out"
                style={{ width: `${progress}%` }}
              />
              <input
                type="range"
                min="0"
                max="100"
                value={progress}
                onChange={handleSeek}
                className="w-full h-1 bg-transparent appearance-none cursor-pointer [&::-webkit-slider-thumb]:appearance-none [&::-webkit-slider-thumb]:w-2 [&::-webkit-slider-thumb]:h-2 [&::-webkit-slider-thumb]:rounded-full [&::-webkit-slider-thumb]:bg-primary hover:[::-webkit-slider-thumb]:bg-primary/90 [&::-webkit-slider-thumb]:-mt-1"
              />
            </div>

            <span className="text-xs text-muted-foreground font-mono w-10 text-center">
              {formatTime(duration)}
            </span>
          </div>

          <Button
            variant="ghost"
            size="icon"
            className="h-6 w-6 text-muted-foreground hover:text-foreground rounded-full"
            onClick={handleCancel}
            title="Cancel"
          >
            <X className="h-3 w-3" />
          </Button>
        </div>
      )}
    </div>
  );
}