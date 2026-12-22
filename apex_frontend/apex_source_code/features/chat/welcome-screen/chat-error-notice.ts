/**
 * Error text appended to an assistant message when a chat request fails.
 * Moved out of WelcomeScreen.tsx unchanged.
 */
import { formatErrorForUser } from "@/lib/api/error-handler";

export function appendChatErrorNotice(content: string, error: unknown): string {
  const notice = formatErrorForUser(error);
  return content.trim() ? `${content}\n\n${notice}` : notice;
}
