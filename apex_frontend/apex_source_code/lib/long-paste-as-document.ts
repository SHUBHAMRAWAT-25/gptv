/**
 * Very long chat input (pasted code or documents) is hard to send inline: JSON/proxy limits
 * and models work better when the body lives in a text attachment (same idea as ChatGPT/Claude
 * treating large pastes as a document). We spill overflow into a .txt upload while keeping a
 * short instruction line in the visible message when possible.
 */

/** Must stay aligned with ChatInput attachment cap */
export const CHAT_MAX_ATTACHMENTS_PER_MESSAGE = 3;

/**
 * Above this size, full text is uploaded as pasted-content-<timestamp>.txt and the message
 * is replaced with a short note + optional leading instruction.
 */
export const LONG_PASTE_THRESHOLD_CHARS = 12_000;

function extractLeadingInstruction(text: string): string {
  const t = text.trimStart();
  const idx = t.indexOf("\n\n");
  if (idx > 0 && idx <= 5000) {
    return t.slice(0, idx).trim();
  }
  const line1 = t.indexOf("\n");
  if (line1 > 0 && line1 <= 800) {
    return t.slice(0, line1).trim();
  }
  return "";
}

export function prepareLongPasteAsDocument(
  content: string,
  existingFiles: File[] | undefined
): {
  content: string;
  files: File[];
  spilledToTextFile: boolean;
  blockedByAttachmentLimit: boolean;
} {
  const files = existingFiles ? [...existingFiles] : [];

  if (content.length <= LONG_PASTE_THRESHOLD_CHARS) {
    return {
      content,
      files,
      spilledToTextFile: false,
      blockedByAttachmentLimit: false,
    };
  }

  if (files.length >= CHAT_MAX_ATTACHMENTS_PER_MESSAGE) {
    return {
      content,
      files,
      spilledToTextFile: false,
      blockedByAttachmentLimit: true,
    };
  }

  const filename = `pasted-content-${Date.now()}.txt`;
  const pastedFile = new File([content], filename, {
    type: "text/plain;charset=utf-8",
  });
  files.push(pastedFile);

  const instruction = extractLeadingInstruction(content);
  const head =
    instruction ||
    "Please use the attached text file for the full pasted content.";
  const shortMessage = `${head}\n\n---\nFull pasted text (${content.length.toLocaleString()} characters) is attached as **${filename}**. Use the attachment for the complete code or document.`;

  return {
    content: shortMessage,
    files,
    spilledToTextFile: true,
    blockedByAttachmentLimit: false,
  };
}
