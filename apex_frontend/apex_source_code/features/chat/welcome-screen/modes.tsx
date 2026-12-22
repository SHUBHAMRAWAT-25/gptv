/**
 * WelcomeScreen: the feature modes (labels, icons, colours, sample prompts).
 * Moved out of the WelcomeScreen component unchanged; none of it depends on component state.
 */
import React from "react";
import { Mail, Presentation, FileText, Code, ClipboardList, BookOpen, Pencil, AlertTriangle, ClipboardCheck, RefreshCw, GraduationCap, Headphones, Image, Check, Library } from "lucide-react";
import { KNOWLEDGE_BASE_MODE } from "@/features/knowledge-base/useKnowledgeBaseStatus";

export const BUBBLE_COLORS: Record<string, string> = {
  "email assistant": "#312B8B",
  "pdf summary": "#E16B6B",
  "code debugger": "#3B82F6",
  "meeting notes": "#7C3AED",
  "presentation": "#D97706",
  "deep research": "#0EA5E9",
  "content creation": "#EC4899",
  "root cause analysis": "#DC2626",
  "requirement analysis": "#059669",
  "professional rephrase": "#8B5CF6",
  "learning assistant": "#F59E0B",
  "client communication": "#0284C7",
  "text-difference": "#10B981",
  "mcp-connector": "#7C3AED",
  "image-generation": "#DB2777",
  [KNOWLEDGE_BASE_MODE]: "#0F766E"
};

export const getModeLabel = (mode: string): string => {
  const labels: Record<string, string> = {
    "email assistant": "Email Assistant",
    "pdf summary": "PDF Summary",
    "code debugger": "Code Debugger",
    "meeting notes": "Meeting Notes",
    "presentation": "Presentation",
    "deep research": "Deep Research",
    "content creation": "Content Creation",
    "root cause analysis": "Root Cause Analysis",
    "requirement analysis": "Requirement Analysis",
    "professional rephrase": "Professional Rephrase",
    "learning assistant": "Learning Assistant",
    "client communication": "Client Communication",
    "text-difference": "Text Difference",
    "mcp-connector": "MCP Connector",
    "image-generation": "Image generation",
    [KNOWLEDGE_BASE_MODE]: "Knowledge Base"
  };
  return labels[mode] ?? mode;
};

export const getModeIcon = (mode: string, size = "h-3 w-3"): React.ReactNode => {
  const cls = `${size} text-white`;
  switch (mode) {
    case "email assistant": return <Mail className={cls} />;
    case "presentation": return <Presentation className={cls} />;
    case "pdf summary": return <FileText className={cls} />;
    case "code debugger": return <Code className={cls} />;
    case "meeting notes": return <ClipboardList className={cls} />;
    case "deep research": return <BookOpen className={cls} />;
    case "content creation": return <Pencil className={cls} />;
    case "root cause analysis": return <AlertTriangle className={cls} />;
    case "requirement analysis": return <ClipboardCheck className={cls} />;
    case "professional rephrase": return <RefreshCw className={cls} />;
    case "learning assistant": return <GraduationCap className={cls} />;
    case "client communication": return <Headphones className={cls} />;
    case "text-difference": return <FileText className={cls} />;
    case "mcp-connector": return <FileText className={cls} />;
    case "image-generation": return <Image className={cls} />;
    case KNOWLEDGE_BASE_MODE: return <Library className={cls} />;
    default: return <Check className={cls} />; // Return a default icon instead of null
  }
};

export const getGridIcon = (mode: string): React.ReactNode => {
  const cls = "h-5 w-5 text-[#312B8B]";
  switch (mode) {
    case "email assistant": return <Mail className={cls} />;
    case "presentation": return <Presentation className={cls} />;
    case "pdf summary": return <FileText className={cls} />;
    case "code debugger": return <Code className={cls} />;
    case "meeting notes": return <ClipboardList className={cls} />;
    case "deep research": return <BookOpen className={cls} />;
    case "content creation": return <Pencil className={cls} />;
    case "root cause analysis": return <AlertTriangle className={cls} />;
    case "requirement analysis": return <ClipboardCheck className={cls} />;
    case "professional rephrase": return <RefreshCw className={cls} />;
    case "learning assistant": return <GraduationCap className={cls} />;
    case "client communication": return <Headphones className={cls} />;
    case "text-difference": return <FileText className={cls} />;
    case "mcp-connector": return <FileText className={cls} />;
    case "image-generation": return <Image className={cls} />;
    case KNOWLEDGE_BASE_MODE: return <Library className={cls} />;
    default: return <Check className={cls} />; // Return a default icon instead of null
  }
};

export const FEATURE_LIST = [
  { mode: "email assistant", label: "Email Assistant", tooltip: "Assistant to help you write emails" },
  { mode: "presentation", label: "Presentation", tooltip: "Create professional presentations" },
  { mode: "pdf summary", label: "PDF Summary", tooltip: "Summarize PDF documents" },
  { mode: "meeting notes", label: "Meeting Notes", tooltip: "Summarize and organize meeting notes" },
 // { mode: "code debugger", label: "Code Debugger", tooltip: "Debug and fix code issues" },
  { mode: "deep research", label: "Deep Research", tooltip: "Conduct in-depth research on any topic" },
  { mode: "content creation", label: "Content Creation", tooltip: "Create engaging content for any purpose" },
  { mode: "root cause analysis", label: "Root Cause Analysis", tooltip: "Generate RCA documents with corrective actions" },
  { mode: "requirement analysis", label: "Requirement Analysis", tooltip: "Review BRDs and identify gaps and risks" },
  { mode: "professional rephrase", label: "Professional Rephrase", tooltip: "Rewrite messages professionally" },
  { mode: "learning assistant", label: "Learning Assistant", tooltip: "Learn topics with examples and best practices" },
  { mode: "client communication", label: "Client Communication", tooltip: "Draft customer-friendly responses" },
  { mode: "text-difference", label: "Text Difference", tooltip: "Compare original and changed text or code" },
  { mode: "mcp-connector", label: "MCP Connector", tooltip: "Connect to NSE India data sources" },
  { mode: "image-generation", label: "Image generation", tooltip: "Open the image generation tool" },
];

// Shown only while the backend flag KNOWLEDGE_BASE_ENABLED is on (see WelcomeScreen).
export const KNOWLEDGE_BASE_FEATURE = { mode: KNOWLEDGE_BASE_MODE, label: "Knowledge Base", tooltip: "Ask questions answered from NSE circulars" };

export const PINNED_MODES = ["email assistant", "presentation", "pdf summary", "meeting notes"];

export const MODE_SAMPLE_PROMPTS: Record<string, string> = {
  "email assistant": "Draft a professional email to stakeholders about a delayed release and revised timeline.",
  "pdf summary": "Analyze this PDF and provide an executive summary with key points, risks, and action items.",
  "meeting notes": "Convert these notes into structured MOM with action items and owners.",
  "code debugger": "Analyze this code, identify issues, explain the root cause, and provide fixes.",
  "presentation": "Create a professional presentation with slide titles, content, and speaker notes.",
  "deep research": "Conduct detailed research and provide findings, comparisons, trends, and recommendations.",
  "content creation": "Create engaging, professional content optimized for the target audience.",
  "root cause analysis": "Generate an RCA document with impact, root cause, and corrective actions.",
  "requirement analysis": "Review this BRD and identify gaps, risks, and clarification questions.",
  "professional rephrase": "Rewrite this message to be professional, concise, and polite.",
  "learning assistant": "Explain this topic with simple examples and best practices.",
  "client communication": "Draft a customer-friendly response to this support escalation.",
  "text-difference": "Paste original text in the first area and modified text in the second area to compare differences",
  "mcp-connector": "Query NSE India data sources for CXOs, Board of Directors, and other corporate information",
  "image-generation": "A photorealistic product photo of a smartwatch on a marble desk, soft studio lighting",
  [KNOWLEDGE_BASE_MODE]: "What circulars did NSE issue this week on Currency Derivatives?"
};

export const SUGGESTED_PROMPTS = [
  "Summarize this meeting into action items",
  "Create a weekly work plan for me",
  "Draft a professional email reply",
  "Turn my rough notes into clean documentation",
];
