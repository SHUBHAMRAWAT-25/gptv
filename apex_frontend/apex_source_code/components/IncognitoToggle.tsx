
"use client";

import { useState, useEffect } from "react";
import { Moon, EyeOff } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { useTemporaryChat } from "@/context/TemporaryChatContext";

interface IncognitoToggleProps {
  isIncognitoMode?: boolean;
  onToggle?: (isEnabled: boolean) => void;
}

export function IncognitoToggle({ isIncognitoMode = false, onToggle }: IncognitoToggleProps) {
  const { isTemporaryChatEnabled, toggleTemporaryChat } = useTemporaryChat();
  const [isEnabled, setIsEnabled] = useState(isIncognitoMode);
  const [mounted, setMounted] = useState(false);

  useEffect(() => {
    setMounted(true);
  }, []);

  useEffect(() => {
    setIsEnabled(isIncognitoMode);
  }, [isIncognitoMode]);

  const handleToggle = () => {
    const newState = !isEnabled;
    setIsEnabled(newState);
    if (onToggle) {
      onToggle(newState);
    }
    // Also toggle the temporary chat context
    toggleTemporaryChat();
  };

  if (!mounted) {
    return (
      <Button variant="icon" size="icon-sm" className="shrink-0 opacity-0 pointer-events-none">
        <Moon className="h-4 w-4" />
      </Button>
    );
  }

  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <Button
          variant="icon"
          size="icon-sm"
          onClick={handleToggle}
          className="shrink-0 relative"
          style={{
            backgroundColor: isEnabled ? "#3B82F6" : "transparent",
            border: isEnabled ? "none" : "1px solid rgba(255, 255, 255, 0.2)",
          }}
        >
          {isEnabled ? (
            <EyeOff className="h-4 w-4 text-white" />
          ) : (
            <Moon className="h-4 w-4" />
          )}
          {isEnabled && (
            <TooltipContent>
              Temporary Chat Mode
            </TooltipContent>
          )}
        </Button>
      </TooltipTrigger>
    </Tooltip>
  );
}
