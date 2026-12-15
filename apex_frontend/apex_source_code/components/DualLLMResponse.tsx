"use client";

import { useState, useEffect, useRef, useMemo } from "react";
import { cn } from "@/lib/utils";
import { Check, X, ChevronDown, ChevronUp } from "lucide-react";
import ReactMarkdown from "react-markdown";

interface DualLLMResponseProps {
  response1: { content: string; model: string; messageId: string };
  response2: { content: string; model: string; messageId: string };
  /** Controlled selection state — the parent is the source of truth. */
  selected?: "response1" | "response2" | null;
  onAccept: (selected: "response1" | "response2") => void;
  onDismiss: () => void;
}

interface DiffToken {
  type: "same" | "added" | "removed" | "changed";
  text: string;
}

function computeDiff(text1: string, text2: string): { diff1: DiffToken[]; diff2: DiffToken[] } {
  // Simple word-level diff algorithm
  const words1 = text1.split(/(\s+)/);
  const words2 = text2.split(/(\s+)/);

  const diff1: DiffToken[] = [];
  const diff2: DiffToken[] = [];

  let i = 0, j = 0;

  while (i < words1.length || j < words2.length) {
    if (i < words1.length && j < words2.length && words1[i] === words2[j]) {
      diff1.push({ type: "same", text: words1[i] });
      diff2.push({ type: "same", text: words2[j] });
      i++;
      j++;
    } else {
      // Find common sequence
      let found = false;
      for (let k = i + 1; k < Math.min(i + 10, words1.length); k++) {
        if (words1[k] === words2[j]) {
          // Words from i to k-1 in text1 are removed
          for (let x = i; x < k; x++) {
            diff1.push({ type: "removed", text: words1[x] });
          }
          found = true;
          break;
        }
      }
      for (let k = j + 1; k < Math.min(j + 10, words2.length); k++) {
        if (words2[k] === words1[i]) {
          // Words from j to k-1 in text2 are added
          for (let x = j; x < k; x++) {
            diff2.push({ type: "added", text: words2[x] });
          }
          found = true;
          break;
        }
      }

      if (!found) {
        // No common sequence found, mark as changed
        if (i < words1.length) {
          diff1.push({ type: "changed", text: words1[i] });
          i++;
        }
        if (j < words2.length) {
          diff2.push({ type: "changed", text: words2[j] });
          j++;
        }
      }
    }
  }

  return { diff1, diff2 };
}

export function DualLLMResponse({ response1, response2, selected = null, onAccept, onDismiss }: DualLLMResponseProps) {
  const [showDiff, setShowDiff] = useState(false);
  const [diff1, setDiff1] = useState<DiffToken[]>([]);
  const [diff2, setDiff2] = useState<DiffToken[]>([]);
  const [expanded1, setExpanded1] = useState(true);
  const [expanded2, setExpanded2] = useState(true);

  // Check if responses are empty (loading state)
  const isLoading = !response1.content.trim() || !response2.content.trim();

  // Force re-render on content changes to ensure streaming updates are visible
  const response1Key = useMemo(() => response1.content, [response1.content]);
  const response2Key = useMemo(() => response2.content, [response2.content]);

  useEffect(() => {
    if (showDiff) {
      const { diff1, diff2 } = computeDiff(response1.content, response2.content);
      setDiff1(diff1);
      setDiff2(diff2);
    }
  }, [showDiff, response1.content, response2.content]);

  const handleAccept = (response: "response1" | "response2") => {
    onAccept(response);
  };

  const handleDismiss = () => {
    onDismiss();
  };

  const renderDiffTokens = (tokens: DiffToken[], model: string) => {
    return tokens.map((token, idx) => {
      let className = "";
      let content = token.text;

      if (token.type === "same") {
        className = "text-gray-800 dark:text-gray-200";
      } else if (token.type === "added") {
        className = "bg-green-100 dark:bg-green-900/30 text-green-800 dark:text-green-300";
      } else if (token.type === "removed") {
        className = "bg-red-100 dark:bg-red-900/30 text-red-800 dark:text-red-300";
      } else if (token.type === "changed") {
        className = "bg-yellow-100 dark:bg-yellow-900/30 text-yellow-800 dark:text-yellow-300";
      }

      return <span key={idx} className={className}>{content}</span>;
    });
  };

  return (
    <div className="w-full max-w-6xl mx-auto py-4 min-w-0">
      {/* Header with model names and action buttons */}
      <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between mb-4 px-2 min-w-0">
        {/* "Response 1" / "Response 2" labels hidden on request */}
        <div className="flex items-center gap-4 min-w-0" />
        <div className="flex items-center gap-2 shrink-0">
          {/* "Show Diff" button hidden on request */}
          <button
            onClick={() => setShowDiff(!showDiff)}
            className="hidden px-3 py-1.5 text-sm font-medium text-gray-700 dark:text-gray-300 bg-gray-100 dark:bg-gray-800 hover:bg-gray-200 dark:hover:bg-gray-700 rounded-lg transition-colors"
          >
            {showDiff ? "Hide Diff" : "Show Diff"}
          </button>
          <button
            onClick={handleDismiss}
            className="p-2 text-gray-500 hover:text-red-500 hover:bg-red-50 dark:hover:bg-red-900/20 rounded-lg transition-colors"
            title="Dismiss dual LLM view"
          >
            <X className="h-5 w-5" />
          </button>
        </div>
      </div>

      {/* Split view for responses */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        {/* Response 1 */}
        <div
          className={cn(
            "flex flex-col border rounded-xl overflow-hidden bg-white dark:bg-gray-800 shadow-sm transition-all duration-200",
            selected === "response1"
              ? "border-green-500 dark:border-green-500 ring-2 ring-green-500/30"
              : "border-gray-200 dark:border-gray-700",
            selected && selected !== "response1" ? "opacity-60" : ""
          )}
        >
          <div className="flex items-center justify-between px-4 py-3 bg-gray-50 dark:bg-gray-900/50 border-b border-gray-200 dark:border-gray-700">
            <div className="flex items-center gap-2 min-w-0">
              <span className="text-sm font-medium text-gray-700 dark:text-gray-300">Response 1</span>
              {selected === "response1" && (
                <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-green-100 dark:bg-green-900/40 text-green-700 dark:text-green-300 text-[11px] font-semibold">
                  <Check className="h-3 w-3" />
                  Selected
                </span>
              )}
            </div>
            <button
              onClick={() => setExpanded1(!expanded1)}
              className="p-1.5 text-gray-500 hover:text-gray-700 dark:hover:text-gray-300 rounded-lg transition-colors"
            >
              {expanded1 ? <ChevronUp className="h-4 w-4" /> : <ChevronDown className="h-4 w-4" />}
            </button>
          </div>
          <div className={`overflow-y-auto overflow-x-hidden p-4 max-h-[min(50vh,400px)] ${expanded1 ? "block" : "hidden"}`}>
            <div className="prose dark:prose-invert max-w-none break-words">
              <ReactMarkdown key={response1Key}>{response1.content}</ReactMarkdown>
            </div>
          </div>
          <div className="px-4 py-3 bg-gray-50 dark:bg-gray-900/50 border-t border-gray-200 dark:border-gray-700 flex justify-center">
            <button
              onClick={() => handleAccept("response1")}
              className={cn(
                "flex items-center gap-2 px-4 py-2 rounded-lg font-medium transition-colors",
                selected === "response1"
                  ? "bg-green-600 text-white hover:bg-green-700"
                  : "bg-green-100 dark:bg-green-900/30 text-green-700 dark:text-green-400 hover:bg-green-200 dark:hover:bg-green-900/50",
                isLoading ? "opacity-50 cursor-not-allowed" : ""
              )}
              disabled={isLoading}
            >
              <Check className="h-4 w-4" />
              {isLoading ? "Generating..." : (selected === "response1" ? "Selected" : "Select this response")}
            </button>
          </div>
        </div>

        {/* Response 2 */}
        <div
          className={cn(
            "flex flex-col border rounded-xl overflow-hidden bg-white dark:bg-gray-800 shadow-sm transition-all duration-200",
            selected === "response2"
              ? "border-green-500 dark:border-green-500 ring-2 ring-green-500/30"
              : "border-gray-200 dark:border-gray-700",
            selected && selected !== "response2" ? "opacity-60" : ""
          )}
        >
          <div className="flex items-center justify-between px-4 py-3 bg-gray-50 dark:bg-gray-900/50 border-b border-gray-200 dark:border-gray-700">
            <div className="flex items-center gap-2 min-w-0">
              <span className="text-sm font-medium text-gray-700 dark:text-gray-300">Response 2</span>
              {selected === "response2" && (
                <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-green-100 dark:bg-green-900/40 text-green-700 dark:text-green-300 text-[11px] font-semibold">
                  <Check className="h-3 w-3" />
                  Selected
                </span>
              )}
            </div>
            <button
              onClick={() => setExpanded2(!expanded2)}
              className="p-1.5 text-gray-500 hover:text-gray-700 dark:hover:text-gray-300 rounded-lg transition-colors"
            >
              {expanded2 ? <ChevronUp className="h-4 w-4" /> : <ChevronDown className="h-4 w-4" />}
            </button>
          </div>
          <div className={`overflow-y-auto overflow-x-hidden p-4 max-h-[min(50vh,400px)] ${expanded2 ? "block" : "hidden"}`}>
            <div className="prose dark:prose-invert max-w-none break-words">
              <ReactMarkdown key={response2Key}>{response2.content}</ReactMarkdown>
            </div>
          </div>
          <div className="px-4 py-3 bg-gray-50 dark:bg-gray-900/50 border-t border-gray-200 dark:border-gray-700 flex justify-center">
            <button
              onClick={() => handleAccept("response2")}
              className={cn(
                "flex items-center gap-2 px-4 py-2 rounded-lg font-medium transition-colors",
                selected === "response2"
                  ? "bg-green-600 text-white hover:bg-green-700"
                  : "bg-green-100 dark:bg-green-900/30 text-green-700 dark:text-green-400 hover:bg-green-200 dark:hover:bg-green-900/50",
                isLoading ? "opacity-50 cursor-not-allowed" : ""
              )}
              disabled={isLoading}
            >
              <Check className="h-4 w-4" />
              {isLoading ? "Generating..." : (selected === "response2" ? "Selected" : "Select this response")}
            </button>
          </div>
        </div>
      </div>

      {/* Diff view (shown below split view) */}
      {showDiff && (
        <div className="mt-4 space-y-4">
          <div className="border border-gray-200 dark:border-gray-700 rounded-xl overflow-hidden bg-white dark:bg-gray-800 shadow-sm">
            <div className="px-4 py-3 bg-gray-50 dark:bg-gray-900/50 border-b border-gray-200 dark:border-gray-700">
              <h3 className="text-sm font-medium text-gray-700 dark:text-gray-300">
                Differences between responses
              </h3>
            </div>
            <div className="p-4 space-y-4">
              <div>
                <h4 className="text-xs font-semibold text-gray-500 dark:text-gray-400 uppercase mb-2">
                  Response 1 (changes)
                </h4>
                <div className="prose dark:prose-invert max-w-none text-sm">
                  <div dangerouslySetInnerHTML={{ __html: diff1.map((token: DiffToken) => {
                    if (token.type === "same") return token.text;
                    if (token.type === "removed") return `<del>${token.text}</del>`;
                    if (token.type === "changed") return `<strong>${token.text}</strong>`;
                    return token.text;
                  }).join("") }} />
                </div>
              </div>
              <div>
                <h4 className="text-xs font-semibold text-gray-500 dark:text-gray-400 uppercase mb-2">
                  Response 2 (changes)
                </h4>
                <div className="prose dark:prose-invert max-w-none text-sm">
                  <div dangerouslySetInnerHTML={{ __html: diff2.map((token: DiffToken) => {
                    if (token.type === "same") return token.text;
                    if (token.type === "added") return `<ins>${token.text}</ins>`;
                    if (token.type === "changed") return `<strong>${token.text}</strong>`;
                    return token.text;
                  }).join("") }} />
                </div>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}