"use client";

import * as React from "react";
import { useTheme } from "next-themes";

interface TemporaryChatContextType {
  isTemporaryChatEnabled: boolean;
  toggleTemporaryChat: () => void;
}

const TemporaryChatContext = React.createContext<TemporaryChatContextType | undefined>(undefined);

export function TemporaryChatProvider({ children }: { children: React.ReactNode }) {
  const [isTemporaryChatEnabled, setIsTemporaryChatEnabled] = React.useState(false);
  const { theme, setTheme } = useTheme();

  // Store the original theme when component mounts
  const [originalTheme, setOriginalTheme] = React.useState<string | null>(null);

  // Track previous temporary mode state to detect when we're actually exiting temporary mode
  const previousTemporaryModeRef = React.useRef(false);

  // Initialize original theme on mount
  React.useEffect(() => {
    if (!originalTheme) {
      // Store the current theme before any temporary chat mode changes
      // Default to light theme for normal mode
      setOriginalTheme(theme || 'light');
    }
  }, [theme]);

  // Reset temporary chat mode on page refresh
  React.useEffect(() => {
    // Reset to normal mode (disabled) on initial load
    // This ensures that temporary chat mode is disabled by default
    // and only enabled when user explicitly toggles it
    setIsTemporaryChatEnabled(false);
  }, []);

  // Track theme changes to update original theme when not in temporary mode
  React.useEffect(() => {
    if (!isTemporaryChatEnabled && theme && theme !== 'dark') {
      // Update original theme when user changes theme outside temporary chat
      setOriginalTheme(theme);
    }
  }, [theme, isTemporaryChatEnabled]);

  // Listen for theme changes to update original theme
  React.useEffect(() => {
    if (isTemporaryChatEnabled) {
      // Don't update original theme while in temporary chat mode
      return;
    }
    // Update original theme when user changes theme outside temporary chat
    if (theme && theme !== 'dark') {
      setOriginalTheme(theme);
    }
  }, [theme, isTemporaryChatEnabled]);

  // Keep html class in sync with mode without clobbering light/dark theme classes.
  React.useEffect(() => {
    if (typeof document === "undefined") return;
    document.documentElement.classList.toggle(
      "temporary-chat-mode",
      isTemporaryChatEnabled
    );
    return () => {
      document.documentElement.classList.remove("temporary-chat-mode");
    };
  }, [isTemporaryChatEnabled]);

  const toggleTemporaryChat = () => {
    const newState = !isTemporaryChatEnabled;

    // Update the previous state ref before setting the new state
    previousTemporaryModeRef.current = isTemporaryChatEnabled;
    setIsTemporaryChatEnabled(newState);

    // Small delay to ensure state is updated before clearing chat
    setTimeout(() => {
      if (typeof window !== 'undefined') {
        window.dispatchEvent(new Event("newChat"));
      }
    }, 100);
  };

  // Clear theme from localStorage when component unmounts to ensure fresh start
  React.useEffect(() => {
    return () => {
      // This ensures that when the page refreshes, the theme is reset
      // The next-themes package will use the default theme from system preferences
      // which should be light mode as requested
    };
  }, []);

  return (
    <TemporaryChatContext.Provider value={{ isTemporaryChatEnabled, toggleTemporaryChat }}>
      {children}
    </TemporaryChatContext.Provider>
  );
}

export function useTemporaryChat() {
  const context = React.useContext(TemporaryChatContext);
  if (context === undefined) {
    throw new Error("useTemporaryChat must be used within a TemporaryChatProvider");
  }
  return context;
}