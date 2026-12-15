"use client";

import { useState, useEffect, useRef } from "react";

interface TickerProps {
  messages: string[];
  speed?: number;
  pauseOnHover?: boolean;
  className?: string;
}

export function Ticker({ messages, speed = 1, pauseOnHover = true, className = "" }: TickerProps) {
  const [currentMessageIndex, setCurrentMessageIndex] = useState(0);
  const [isPaused, setIsPaused] = useState(false);
  const tickerRef = useRef<HTMLDivElement>(null);

  // Get actual messages array with proper typing
  const messageArray = Array.isArray(messages) ? messages : [];

  useEffect(() => {
    if (messageArray.length === 0) return;

    const interval = setInterval(() => {
      if (!isPaused) {
        setCurrentMessageIndex((prev: number) =>
          prev === messageArray.length - 1 ? 0 : prev + 1
        );
      }
    }, 3000 * speed);

    return () => clearInterval(interval);
  }, [messageArray.length, isPaused, speed]);

  const handleMouseEnter = () => {
    if (pauseOnHover) setIsPaused(true);
  };

  const handleMouseLeave = () => {
    if (pauseOnHover) setIsPaused(false);
  };

  if (messageArray.length === 0) return null;

  return (
    <div
      className={`overflow-hidden ${className}`}
      onMouseEnter={handleMouseEnter}
      onMouseLeave={handleMouseLeave}
    >
      <div
        ref={tickerRef}
        className={`flex items-center whitespace-nowrap ${isPaused ? '' : 'animate-scroll'}`}
        style={{
          animationDuration: `${30 * speed}s`,
          animationDelay: '0s',
          animationIterationCount: 'infinite',
          animationTimingFunction: 'linear',
          animationFillMode: 'forwards',
          width: '200%',
        }}
      >
        {messageArray.map((message, index) => (
          <span
            key={`first-${index}`}
            className={`text-xs sm:text-sm font-medium text-white bg-primary px-3 py-1.5 mx-1.5 rounded-full`}
          >
            {message}
          </span>
        ))}
        {messageArray.map((message, index) => (
          <span
            key={`second-${index}`}
            className={`text-xs sm:text-sm font-medium text-white bg-primary px-3 py-1.5 mx-1.5 rounded-full`}
          >
            {message}
          </span>
        ))}
      </div>
    </div>
  );
}
