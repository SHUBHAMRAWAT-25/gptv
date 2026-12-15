/**
 * Chat types enumeration for proper isolation of different chat sources
 */
export enum ChatType {
  NSE_GPT = 'chatbot',
  HELPDESK = 'helpdesk_qa',
  IMAGE_SUMMARY = 'image_summary',
  PDF_SUMMARY = 'pdf_summary',
  MEETING_NOTES = 'meeting_notes',
}

/**
 * Chat type labels for display purposes
 */
export const CHAT_TYPE_LABELS: { [key: string]: string } = {
  [ChatType.NSE_GPT]: 'NSE GPT',
  [ChatType.HELPDESK]: 'Helpdesk Chat',
  [ChatType.IMAGE_SUMMARY]: 'Image Summary',
  [ChatType.PDF_SUMMARY]: 'PDF Summary',
  [ChatType.MEETING_NOTES]: 'Meeting Notes',
};

/**
 * Get the appropriate tool_id for a given chat type
 */
export function getToolIdForChatType(chatType: ChatType): string {
  return chatType;
}

/**
 * Get the chat type from a tool_id
 */
export function getChatTypeFromToolId(toolId: string): ChatType | null {
  if (toolId === ChatType.NSE_GPT) return ChatType.NSE_GPT;
  if (toolId === ChatType.HELPDESK) return ChatType.HELPDESK;
  if (toolId === ChatType.IMAGE_SUMMARY) return ChatType.IMAGE_SUMMARY;
  if (toolId === ChatType.PDF_SUMMARY) return ChatType.PDF_SUMMARY;
  if (toolId === ChatType.MEETING_NOTES) return ChatType.MEETING_NOTES;
  return null;
}