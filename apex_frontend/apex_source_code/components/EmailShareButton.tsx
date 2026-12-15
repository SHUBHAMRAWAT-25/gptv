"use client";

import { useState } from "react";
import { Send, Check } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";

interface EmailShareButtonProps {
  text: string;
  subject?: string;
  messageId: string;
}

export function EmailShareButton({ text, subject, messageId }: EmailShareButtonProps) {
  const [isCopied, setIsCopied] = useState(false);

  // Extract subject from the first line if not provided
  const extractSubject = (content: string): string => {
    if (subject) return subject;

    // Try to extract a meaningful subject from the first line
    const firstLine = content.split('\n')[0]?.trim() || '';

    // Check if the first line contains an explicit subject marker
    const subjectMatch = firstLine.match(/Subject:\s*(.*?)(?:\n|$)/i);
    if (subjectMatch && subjectMatch[1]) {
      let subjectText = subjectMatch[1].trim();

      // Remove markdown formatting from the subject
      subjectText = subjectText
        .replace(/^\*\*\*/, '') // Remove ###
        .replace(/^\*\*/, '')   // Remove **
        .replace(/^\*/, '')     // Remove *
        .replace(/\*\*\*$/, '') // Remove ###
        .replace(/\*\*$/, '')   // Remove **
        .replace(/\*$/, '')     // Remove *
        .trim();

      if (subjectText.length >= 5) {
        return subjectText.substring(0, 100);
      }
    }

    // If no explicit subject found, try to use the first line as subject
    let subjectText = firstLine
      .replace(/^\*\*Subject:\s*/i, '') // Remove **Subject:**
      .replace(/^Subject:\s*/i, '')     // Remove Subject:
      .replace(/^\*\*\*/, '')           // Remove ###
      .replace(/^\*\*/, '')             // Remove **
      .replace(/^\*/, '')               // Remove *
      .replace(/\*\*\*$/, '')           // Remove ###
      .replace(/\*\*$/, '')             // Remove **
      .replace(/\*$/, '')               // Remove *
      .replace(/^\*\*\*\s*/, '')        // Remove ### with space
      .replace(/^\*\*\s*/, '')          // Remove ** with space
      .replace(/^\*\s*/, '')            // Remove * with space
      .trim();

    // Remove any remaining markdown markers from the subject
    subjectText = subjectText
      .replace(/^\*\*/, '')
      .replace(/^\*/, '')
      .replace(/\*\*$/, '')
      .replace(/\*$/, '')
      .trim();

    // If the extracted subject is empty or too short, use a default
    if (!subjectText || subjectText.length < 5) {
      return "APEX Chat Response";
    }

    return subjectText.substring(0, 100); // Limit subject length
  };

  // Clean markdown formatting from text
  const cleanMarkdown = (content: string): string => {
    let cleaned = content;

    // Remove the "Subject:" line completely (including any markdown formatting)
    cleaned = cleaned.replace(/^(\s*[\*\*]*Subject:\s*[\*\*]*[^\n]*)\n*/i, '');

    // Remove markdown headers but keep the text
    cleaned = cleaned.replace(/^#+\s*(.*?)$/gm, '$1');

    // Remove bold/italic markers but preserve the text
    cleaned = cleaned.replace(/\*\*(.*?)\*\*/g, '$1');
    cleaned = cleaned.replace(/\*(.*?)\*/g, '$1');
    cleaned = cleaned.replace(/_(.*?)_/g, '$1');

    // Remove inline code but preserve the text
    cleaned = cleaned.replace(/`(.*?)`/g, '$1');

    // Remove code blocks
    cleaned = cleaned.replace(/```[\s\S]*?```/g, '');

    // Remove horizontal rules but add a blank line for spacing
    cleaned = cleaned.replace(/^\s*[-*_]{3,}\s*$/gm, '\n\n');

    // Convert list items to proper bullet format
    cleaned = cleaned.replace(/^\s*[-*+]\s*(.*?)$/gm, '• $1');
    cleaned = cleaned.replace(/^\s*\d+\.\s*(.*?)$/gm, '• $1');
    cleaned = cleaned.replace(/^\s*[IVX]+[\.)]\s*(.*?)$/gm, '• $1');

    // Remove HTML tags
    cleaned = cleaned.replace(/<[^>]*>/g, '');

    // Normalize line breaks - preserve paragraphs but clean up excessive breaks
    cleaned = cleaned.replace(/\n{3,}/g, '\n\n');
    cleaned = cleaned.replace(/^\n+/, '');
    cleaned = cleaned.replace(/\n+$/, '');

    // Add proper spacing between paragraphs
    cleaned = cleaned.replace(/\n\n+/g, '\n\n');

    return cleaned.trim();
  };

  const handleCopyEmail = () => {
    try {
      const emailSubject = extractSubject(text);
      const cleanedBody = cleanMarkdown(text);
      const emailBody = encodeURIComponent(cleanedBody);
      const mailtoUrl = `mailto:?subject=${encodeURIComponent(emailSubject)}&body=${emailBody}`;

      // Open mailto link
      if (typeof window !== "undefined") {
        window.open(mailtoUrl, '_blank');
      }

      // Show feedback
      setIsCopied(true);
      setTimeout(() => setIsCopied(false), 2000);
    } catch (error) {
      console.error("Failed to open email:", error);
    }
  };

  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <Button
          variant="ghost"
          size="icon"
          className="h-7 w-7 rounded-full transition-colors"
          onClick={handleCopyEmail}
          title="Share via email"
        >
          {isCopied ? (
            <Check className="h-3.5 w-3.5 text-green-500" />
          ) : (
            <Send className="h-3.5 w-3.5" />
          )}
        </Button>
      </TooltipTrigger>
      <TooltipContent>
        <p>Share via email</p>
      </TooltipContent>
    </Tooltip>
  );
}