/**
 * Map UI bubble hints (ChatInput) to LLM instructions.
 * Keep in sync with APEX_Backend/coding_assistant/apex_backend/intent_prompts.py
 */
export function intentInstructionFromHint(hint: string | null | undefined): string | null {
  if (hint == null || typeof hint !== "string") return null;
  const h = hint.trim();
  if (!h) return null;

  if (h.startsWith("CONTROL_KEY-dialog_002|") || (h.includes("CONTROL_KEY") && h.includes("tone-Formal"))) {
    return (
      "The user selected **Email Assistant**.\n" +
      "Write a complete, professional email draft for their topic or situation.\n" +
      "Include: Subject line, greeting, clear body paragraphs, and sign-off.\n" +
      "Tone: formal, concise, and clear. Plain text unless they explicitly want HTML.\n" +
      "If they attached an email file (.eml/.msg), base the reply on that thread.\n"
    );
  }

  if (h.toLowerCase() === "image summary") {
    return (
      "The user selected **Image Summary**.\n" +
      "Summarize and describe the attached image(s): overall content, any visible text (OCR-style), " +
      "objects, charts, and key takeaways. Use structured headings and bullets.\n"
    );
  }

  if (h.toLowerCase() === "pdf summary") {
    return (
      "The user selected **PDF Summary**.\n" +
      "Provide a structured summary: document purpose, main sections, key facts, risks or numbers, " +
      "and conclusions. Use markdown headings and bullets. Ground statements in the file content.\n"
    );
  }

  if (h.toLowerCase() === "code debugger") {
    return (
      "The user selected **Code Debugger**.\n" +
      "Act as a senior developer: diagnose issues, explain root causes, propose fixes with code snippets " +
      "in markdown fences, and mention tests or edge cases.\n"
    );
  }

  if (h.startsWith("CONTROL_KEY-mom|") || h.includes("request_type-bubble")) {
    return (
      "The user selected **Meeting Notes**.\n" +
      "Produce structured meeting minutes: title/date, attendees (if known), agenda, discussion summary, " +
      "decisions, action items with owners, and next steps. If a transcript is attached, extract from it.\n"
    );
  }

  return null;
}
