// API Client for FastAPI Backend Integration
// Base URL: resolveApexBackendBaseUrl() — default http://127.0.0.1:9010 (see lib/backend-url.ts)
// Type definitions based on FastAPI backend OpenAPI 3.1.0 specification
import { getLoginIdSync } from "./api-client-helpers";
import { NULL_SESSION_UUID } from "./constants/constants";
import { resolveApexBackendBaseUrl } from "./backend-url";
import { normalizeApiError, toApiError, type ApiError } from "./api-error";
import { requestIdHeaders } from "./request-id";
import { formatErrorForUser, logErrorForDebugging, USER_FRIENDLY_ERROR_MESSAGE } from "./error-handler";
import { toast } from "sonner";

/**
 * Handle API errors with user-friendly messages and toast notifications
 * This function should be called in catch blocks to ensure consistent error handling
 * @param error The error that was caught
 * @param context Optional context description (e.g., "Loading conversations")
 * @param showToast Whether to show a toast notification (default: true)
 * @returns The formatted user-friendly error message
 */
export function handleApiError(
  error: unknown,
  context: string = "An error occurred",
  showToast: boolean = true
): string {
  const apiError = toApiError(error);
  const errorMessage = formatErrorForUser(error);
  const displayCode = (apiError as any).displayCode || 500;

  // Log the full error for debugging (server-side or client-side)
  logErrorForDebugging(error, context);

  // Show toast notification if requested
  if (showToast) {
    toast.error(errorMessage, {
      description: `Error ${displayCode}: ${context}. Please try again.`,
      duration: 5000,
    });
  }

  return errorMessage;
}

/**
 * Handle API errors with user-friendly messages (without toast)
 * This is useful when you want to handle the error silently or display it differently
 * @param error The error that was caught
 * @param context Optional context description
 * @returns The formatted user-friendly error message
 */
export function handleApiErrorSilent(
  error: unknown,
  context: string = "An error occurred"
): string {
  return handleApiError(error, context, false);
}

/**
* Content key schema for file attachments
*/
export interface ContentKey {
  login_id: string;
  session_id: string; // UUID format
  usecase: string;
  filename: string;
}

/**
* Message schema from backend
*/
export interface Message {
  message_id: string; // UUID format
  text: string;
  role?: string | null;
  time_stamp?: number | null;
  content_type?: string | null; // "image", "text", "audio", "video", "document"
  content_key?: ContentKey | null;
}
/**
* ChatInstruction schema from backend
* Required: login_id, session_id, message
* Optional: context, hint
*/
export interface ChatInstruction {
  login_id: string;
  session_id: string; // UUID format
  message: Message;
  context?: string[] | null;
  hint?: string | null;
}
/**
* Conversation schema from backend
* Required: name, login_id, session_id (but can be null)
* Optional: converse_id, last_modified_time
*/
export interface Conversation {
  converse_id?: string | null; // UUID format
  name: string | null;
  title?: string | null;
  conv?: string | null;
  last_modified_time?: number | null;
  last_updated?: number | null;  //channges_api_integration
  login_id: string | null;
  session_id?: string | null; // UUID format
  chat_id?: string | null;
  last_message? : string | null;
}
export interface ChatResponse {
  content: string;
  done: boolean;
  start?: string;
  chat_id?: string;
  type?: string;
}

/** Structured agent SSE (`event:` / `data:`) or legacy plain/JSON chunks. */
export type ChatStreamChunk =
  | { agent: true; eventType: string; data: Record<string, unknown> }
  | { agent?: false | undefined; content: string; done: boolean };
/**
* Upload file response (structure to be confirmed from actual API response)
*/
export interface UploadFileResponse {
  id?: string;
  name?: string;
  url?: string;
  size?: number;
  type?: string;
  [key: string]: any; // Allow for flexible response structure
}
export interface HealthResponse {
  response: string;
}
// API Client Configuration (same resolution as app/api proxies — see lib/backend-url.ts)
const API_BASE_URL = resolveApexBackendBaseUrl();

/**
 * JWT for browser calls: always from GET /api/jwt (server signs with JWT_SECRET / APEX_JWT_SECRET).
 * Browser must not call generateJWT — production forbids NEXT_PUBLIC-only signing and server secrets
 * are not available in the client bundle, which breaks saveConversation and any route using requireJWT.
 */
async function getAuthToken(): Promise<string | null> {
  if (typeof window === "undefined") {
    return null;
  }

  const sessionId = getSessionId();
  try {
    const res = await fetch("/api/jwt", {
      method: "GET",
      credentials: "include",
      cache: "no-store",
      headers: {
        "X-Session-Id": sessionId,
      },
    });
    if (!res.ok) {
      const errText = await res.text().catch(() => "");
      console.error("JWT route error:", res.status, errText.slice(0, 500));
      return null;
    }
    const json = (await res.json()) as { success?: boolean; token?: string };
    if (json.success && typeof json.token === "string") {
      return json.token;
    }
    return null;
  } catch (error) {
    console.error("Error fetching JWT token:", error);
    return null;
  }
}

/**
 * Get JWT token for use in fetch calls
 * This is exported so other modules can use it to include JWT in their API calls
 */
export async function getJWTToken(): Promise<string | null> {
  return await getAuthToken();
}

/**
 * Fetch a chat artifact blob via `/api/artifacts/:id` with JWT.
 */
export async function fetchChatArtifactBlob(downloadId: string): Promise<Blob> {
  const token = await getJWTToken();
  const headers: Record<string, string> = {};
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }
  const res = await fetch(`/api/artifacts/${encodeURIComponent(downloadId)}`, {
    method: "GET",
    headers,
    cache: "no-store",
  });
  if (!res.ok) {
    let msg = "";
    try {
      const j = (await res.json()) as { message?: string; detail?: string; error?: string };
      msg = j.message || j.detail || j.error || "";
    } catch {
      msg = await res.text().catch(() => "");
    }
    throw new Error((msg || `Download failed (${res.status})`).slice(0, 300));
  }
  return res.blob();
}

/**
 * Download a chat artifact (Excel/PDF/PPT) via `/api/artifacts/:id` with JWT.
 * Plain `<a href>` does not send Authorization; this uses fetch + blob save.
 */
export async function downloadChatArtifact(downloadId: string, filename: string, forPreview: boolean = false): Promise<string | void> {
  const blob = await fetchChatArtifactBlob(downloadId);
  const objectUrl = URL.createObjectURL(blob);

  if (forPreview) {
    // For PDF preview, return the object URL and let the caller manage cleanup
    return objectUrl;
  } else {
    // For direct download, create download link and clean up
    try {
      const a = document.createElement("a");
      a.href = objectUrl;
      a.download = filename || "download";
      document.body.appendChild(a);
      a.click();
      a.remove();
    } finally {
      URL.revokeObjectURL(objectUrl);
    }
  }
}

/** Trigger a browser download from an already-fetched blob (no extra network). */
export function downloadBlobAsFile(blob: Blob, filename: string): void {
  const objectUrl = URL.createObjectURL(blob);
  try {
    const a = document.createElement("a");
    a.href = objectUrl;
    a.download = filename || "download";
    document.body.appendChild(a);
    a.click();
    a.remove();
  } finally {
    URL.revokeObjectURL(objectUrl);
  }
}

/**
 * PDF Generation Response from backend
 */
export interface PdfGenerationResponse {
  success: boolean;
  pdf_url?: string;
  pdf_blob?: string; // Base64 encoded PDF
  filename?: string;
  error?: string;
}

/**
 * Generate PDF from text content using backend API
 *
 * @param content - Text content to convert to PDF
 * @param filename - Optional filename for the PDF
 * @param title - Optional title for the PDF
 * @returns Promise with PDF URL or blob
 */
export async function generatePdfFromBackend(
  content: string,
  filename: string = 'document.pdf',
  title?: string
): Promise<{ url: string; blob: Blob }> {
  try {
    const url = `${API_BASE_URL}/generate-pdf`;
    const headers = await buildHeaders();

    console.log("[API REQUEST] generatePdfFromBackend", {
      method: "POST",
      url,
      headers: { ...headers, Authorization: headers.Authorization ? "Bearer ***" : undefined },
      body: { content, filename, title },
    });

    const response = await fetch(url, {
      method: "POST",
      headers,
      body: JSON.stringify({ content, filename, title }),
    });

    // Log response
    console.log("[API RESPONSE] generatePdfFromBackend", {
      status: response.status,
      statusText: response.statusText,
      ok: response.ok,
    });

    if (!response.ok) {
      throw await normalizeApiError(response);
    }

    // Check content type to determine response format
    const contentType = response.headers.get('Content-Type') || '';
    const disposition = response.headers.get('Content-Disposition') || '';

    if (contentType.includes('application/pdf')) {
      // Backend returns PDF directly
      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      return { url, blob };
    } else {
      // Backend returns JSON with PDF URL or base64
      const data: PdfGenerationResponse = await response.json();

      if (!data.success || !data.pdf_url && !data.pdf_blob) {
        throw new Error(data.error || 'PDF generation failed');
      }

      if (data.pdf_url) {
        // Backend provides URL to download PDF
        const pdfResponse = await fetch(data.pdf_url, {
          method: "GET",
          headers,
        });

        if (!pdfResponse.ok) {
          throw new Error(`Failed to download PDF from ${data.pdf_url}`);
        }

        const blob = await pdfResponse.blob();
        const url = URL.createObjectURL(blob);
        return { url, blob };
      } else if (data.pdf_blob) {
        // Backend provides base64 encoded PDF
        const byteCharacters = atob(data.pdf_blob);
        const byteNumbers = new Array(byteCharacters.length);
        for (let i = 0; i < byteCharacters.length; i++) {
          byteNumbers[i] = byteCharacters.charCodeAt(i);
        }
        const byteArray = new Uint8Array(byteNumbers);
        const blob = new Blob([byteArray], { type: 'application/pdf' });
        const url = URL.createObjectURL(blob);
        return { url, blob };
      } else {
        throw new Error('Invalid PDF response format');
      }
    }
  } catch (error) {
    console.error("Error generating PDF:", error);
    throw error;
  }
}

/**
 * Download PDF generated from backend
 *
 * @param content - Text content to convert to PDF
 * @param filename - Optional filename for the PDF
 * @param title - Optional title for the PDF
 */
export async function downloadPdfFromBackend(
  content: string,
  filename: string = 'document.pdf',
  title?: string
): Promise<void> {
  try {
    const { blob, url } = await generatePdfFromBackend(content, filename, title);

    // Create download link
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();

    // Clean up
    URL.revokeObjectURL(url);
  } catch (error) {
    console.error("Error downloading PDF:", error);
    throw error;
  }
}

/**
 * Preview PDF in iframe using backend generation
 *
 * @param content - Text content to convert to PDF
 * @param filename - Optional filename for the PDF
 * @param title - Optional title for the PDF
 * @returns Promise with PDF URL for iframe
 */
export async function previewPdfFromBackend(
  content: string,
  filename: string = 'document.pdf',
  title?: string
): Promise<string> {
  try {
    const { url } = await generatePdfFromBackend(content, filename, title);
    return url;
  } catch (error) {
    console.error("Error previewing PDF:", error);
    throw error;
  }
}

/**
 * Clean up PDF URLs created by backend generation
 *
 * @param url - PDF URL to revoke
 */
export function cleanupPdfUrl(url: string): void {
  if (typeof window === 'undefined') {
    return;
  }

  try {
    URL.revokeObjectURL(url);
  } catch (error) {
    console.error('Error cleaning up PDF URL:', error);
  }
}

/**
 * PDF Document interface for structured PDF content
 */
export interface PdfDocument {
  title: string;
  author?: string;
  subject?: string;
  keywords?: string[];
  content: string;
  metadata?: Record<string, string>;
}

/**
 * Generate structured PDF document
 *
 * @param document - PDF document structure
 * @param filename - Optional filename for the PDF
 * @returns Promise with PDF URL and blob
 */
export async function generateStructuredPdf(
  document: PdfDocument,
  filename: string = 'document.pdf'
): Promise<{ url: string; blob: Blob }> {
  try {
    const url = `${API_BASE_URL}/generate-structured-pdf`;
    const headers = await buildHeaders();

    console.log("[API REQUEST] generateStructuredPdf", {
      method: "POST",
      url,
      headers: { ...headers, Authorization: headers.Authorization ? "Bearer ***" : undefined },
      body: document,
    });

    const response = await fetch(url, {
      method: "POST",
      headers,
      body: JSON.stringify(document),
    });

    console.log("[API RESPONSE] generateStructuredPdf", {
      status: response.status,
      statusText: response.statusText,
      ok: response.ok,
    });

    if (!response.ok) {
      throw await normalizeApiError(response);
    }

    const contentType = response.headers.get('Content-Type') || '';
    const blob = await response.blob();
    const pdfUrl = URL.createObjectURL(blob);

    return { url: pdfUrl, blob };
  } catch (error) {
    console.error("Error generating structured PDF:", error);
    throw error;
  }
}

/**
 * Convert HTML to PDF using backend service
 *
 * @param html - HTML content to convert to PDF
 * @param filename - Optional filename for the PDF
 * @returns Promise with PDF URL and blob
 */
export async function convertHtmlToPdf(
  html: string,
  filename: string = 'document.pdf'
): Promise<{ url: string; blob: Blob }> {
  try {
    const url = `${API_BASE_URL}/convert-html-to-pdf`;
    const headers = await buildHeaders();

    console.log("[API REQUEST] convertHtmlToPdf", {
      method: "POST",
      url,
      headers: { ...headers, Authorization: headers.Authorization ? "Bearer ***" : undefined },
      body: { html, filename },
    });

    const response = await fetch(url, {
      method: "POST",
      headers,
      body: JSON.stringify({ html, filename }),
    });

    console.log("[API RESPONSE] convertHtmlToPdf", {
      status: response.status,
      statusText: response.statusText,
      ok: response.ok,
    });

    if (!response.ok) {
      throw await normalizeApiError(response);
    }

    const blob = await response.blob();
    const pdfUrl = URL.createObjectURL(blob);

    return { url: pdfUrl, blob };
  } catch (error) {
    console.error("Error converting HTML to PDF:", error);
    throw error;
  }
}

/**
 * Check if backend PDF generation service is available
 *
 * @returns Promise with service availability status
 */
export async function checkPdfServiceAvailability(): Promise<boolean> {
  try {
    const url = `${API_BASE_URL}/health`;
    const response = await fetch(url, {
      method: "GET",
      mode: "cors",
      credentials: "omit",
    });

    if (response.ok) {
      const data = await response.json().catch(() => ({}));
      return data.response === "pong" && data.pdf_service_available !== false;
    }

    return false;
  } catch (error) {
    console.error("Error checking PDF service availability:", error);
    return false;
  }
}
// Helper function to generate UUID v4
// Falls back to manual generation if crypto.randomUUID() is not available
function generateUUID(): string {
  // Try to use native crypto.randomUUID() if available
  if (typeof crypto !== "undefined" && crypto.randomUUID) {
    try {
      return crypto.randomUUID();
    } catch (e) {
      // Fall through to manual generation
    }
  }
  // Fallback: Manual UUID v4 generation
  // Format: xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx
  return "xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx".replace(/[xy]/g, function (c) {
    const r = (Math.random() * 16) | 0;
    const v = c === "x" ? r : (r & 0x3) | 0x8;
    return v.toString(16);
  });
}

// Helper function to get user session info
// Uses the centralized helper that reads from WFA header
function getLoginId(): string {
  return getLoginIdSync();
}
function getSessionId(): string {
  if (typeof window === "undefined") {
    // Generate a UUID v4 for server-side (simple version)
    return NULL_SESSION_UUID;
  }
  // Get or create session ID
  let sessionId = localStorage.getItem("session_id");
  if (!sessionId) {
    // Generate UUID v4
    sessionId = generateUUID();
    localStorage.setItem("session_id", sessionId);
  }
  return sessionId;
}

/**
 * Sanitize user input to prevent log injection and other security issues
 * This function is safe to use for logging user-controlled data
 * @param input - The user input to sanitize
 * @returns Sanitized string safe for logging
 */
export function sanitizeForLogging(input: string | null | undefined): string {
  if (!input) {
    return '';
  }

  // Convert to string if not already
  const str = String(input);

  // Remove control characters that could be used for log injection
  // Keep basic printable ASCII and common Unicode characters
  return str.replace(/[\x00-\x1F\x7F]/g, '');
}

/**
* Determine content type from file MIME type
* @param file - The file to analyze
* @returns Content type: "image", "text", "audio", "video", or "document"
*/
export function getContentTypeFromFile(file: File): string {
  const mimeType = file.type.toLowerCase();
  
  // Image types
  if (mimeType.startsWith("image/")) {
    return "image";
  }
  
  // Audio types
  if (mimeType.startsWith("audio/")) {
    return "audio";
  }
  
  // Video types
  if (mimeType.startsWith("video/")) {
    return "video";
  }
  
  // Text types
  if (
    mimeType.startsWith("text/") ||
    mimeType === "application/json" ||
    mimeType === "application/xml" ||
    mimeType === "application/javascript"
  ) {
    return "text";
  }
  
  // Default to document for PDFs, Word docs, Excel, etc.
  return "document";
}
// Helper function to build headers
async function buildHeaders(includeAuth: boolean = true): Promise<Record<string, string>> {
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    ...requestIdHeaders(),
  };
  if (includeAuth) {
    const token = await getAuthToken();
    if (token) {
      headers["Authorization"] = `Bearer ${token}`;
    }
  }
  return headers;
}
// API Client Functions
/**
* Send a chat message and get streaming response
* POST /chat/{ChatInstruction}
*
* Note: The endpoint path shows {ChatInstruction} but OpenAPI spec shows requestBody is required.
* This uses request body as per OpenAPI specification.
*
* @param messageText - The text message to send
* @param conversationId - Optional conversation ID (converse_id)
* @param context - Optional context array
* @param hint - Optional hint string
* @param fileInfo - Optional file information for attachments (content_type and content_key)
*/
export async function sendChatMessage(
  messageText: string,
  conversationId?: string,
  context?: string[] | null,
  hint?: string | null,
  fileInfo?: { content_type: string; content_key: ContentKey } | null
): Promise<ReadableStream<Uint8Array> | null> {
  const loginId = getLoginId();
  const sessionId = getSessionId();
  const messageId = typeof window !== "undefined" ? generateUUID() : NULL_SESSION_UUID;
  
  const message: Message = {
    message_id: messageId,
    text: messageText,
    role: "user",
    time_stamp: Date.now(),
  };
  
  if (fileInfo) {
    message.content_type = fileInfo.content_type;
    message.content_key = fileInfo.content_key;
  }
  
  const instruction: ChatInstruction = {
    login_id: loginId,
    session_id: sessionId,
    message: message,
    context: context || null,
    hint: hint || null,
  };
  
  const url = `${API_BASE_URL}/chat/{ChatInstruction}`;
  const requestBody = JSON.stringify(instruction);
  const headers = await buildHeaders();

  console.log("[STREAM ORCHESTRATOR] Submitting POST /chat", url);
  const initResponse = await fetch(url, {
    method: "POST",
    headers,
    body: requestBody,
  });

  if (!initResponse.ok) {
    throw await normalizeApiError(initResponse);
  }

  const initData = await initResponse.json();
  const requestId = initData.request_id;
  if (!requestId) throw new Error("No request_id returned from /chat");

  return new ReadableStream({
    async start(controller) {
      let lastIndex = 0;
      const encoder = new TextEncoder();
      let isDone = false;
      let buffer = "";

      const streamHeaders: Record<string, string> = {
        ...requestIdHeaders(),
      };
      const streamToken = await getAuthToken();
      if (streamToken) {
        streamHeaders["Authorization"] = `Bearer ${streamToken}`;
      }

      const enqueueSse = (eventType: string, data: any) => {
        const payload = `event: ${eventType}\ndata: ${JSON.stringify(data)}\n\n`;
        controller.enqueue(encoder.encode(payload));
      };

      // Mode 1: SSE
      console.log(`[STREAM ORCHESTRATOR] Transport Phase 1: SSE for ${requestId} at index ${lastIndex}`);
      try {
        const sseController = new AbortController();
        const watchdog = setTimeout(() => sseController.abort(new Error("TIMEOUT")), 5000);
        
        const sseResponse = await fetch(`${API_BASE_URL}/chat/stream/${requestId}?last_index=${lastIndex}`, {
          signal: sseController.signal,
          headers: streamHeaders,
        });

        if (sseResponse.status === 401 || sseResponse.status === 403) {
          enqueueSse("error", {
            code: "AUTH_STREAM",
            message: "Authentication failed or stream access denied.",
          });
          controller.close();
          return;
        }
        
        if (sseResponse.ok && sseResponse.body) {
           const reader = sseResponse.body.getReader();
           const decoder = new TextDecoder();
           
           while (true) {
             const { value, done } = await reader.read();
             clearTimeout(watchdog); // Active data clears watchdog
             if (done) break;

             const chunk = decoder.decode(value, { stream: true });

             // Process chunk immediately without buffering for true line-by-line streaming
             let buffer = chunk;
             let parts = buffer.split("\n\n");
             buffer = parts.pop() || "";

             for (const part of parts) {
               // Redis stores one list index per event (tokens, keepalive, …).
               // Advance cursor for every SSE event except synthetic stream completion.
               const evLine = part.match(/^event:\s*(\S+)/m);
               const evName = evLine ? evLine[1].trim() : "";
               if (part.includes("event: done") || evName === "done") {
                  isDone = true;
               } else if (evName) {
                  lastIndex++;
               }
               controller.enqueue(encoder.encode(part + "\n\n"));
             }
           }
        } else {
           throw new Error("SSE Stream failed or HTTP error");
        }
      } catch (err) {
        console.warn(`[STREAM ORCHESTRATOR] SSE Failed/Aborted, will escalate to WebSocket. Error:`, err);
      }

      if (isDone) {
        controller.close();
        return;
      }

      // Mode 2: WebSocket
      console.log(`[STREAM ORCHESTRATOR] Transport Phase 2: WebSocket fallback for ${requestId} at index ${lastIndex}`);
      try {
        const wsProtocol = API_BASE_URL.startsWith("https") ? "wss" : "ws";
        const wsHost = API_BASE_URL.replace(/^https?:\/\//, "");
        const wsUrl =
          `${wsProtocol}://${wsHost}/ws/chat/${requestId}` +
          (streamToken
            ? `?access_token=${encodeURIComponent(streamToken)}`
            : "");
        
        await new Promise<void>((resolve, reject) => {
           const ws = new WebSocket(wsUrl);
           let wsWatchdog = setTimeout(() => {
              ws.close();
              reject(new Error("WS Timeout"));
           }, 5000);
           
           ws.onopen = () => {
              ws.send(JSON.stringify({ last_index: lastIndex }));
           };
           ws.onmessage = (event) => {
              clearTimeout(wsWatchdog);
              wsWatchdog = setTimeout(() => { ws.close(); reject(new Error("WS Timeout via idle")); }, 5000);
              const data = JSON.parse(event.data);
              if (data.type === "done") {
                  isDone = true;
                  ws.close();
                  resolve();
              } else {
                  // Same index semantics as Redis list (including keepalive slots).
                  if (data.type !== "keepalive") {
                    enqueueSse(data.type, data.data);
                  }
                  lastIndex++;
              }
           };
           ws.onerror = () => {
              clearTimeout(wsWatchdog);
              reject(new Error("WS Error detected"));
           };
           ws.onclose = () => {
              clearTimeout(wsWatchdog);
              resolve();
           };
        });
      } catch (err) {
        console.warn(`[STREAM ORCHESTRATOR] WS Failed/Dropped, escalating to Polling interval. Error:`, err);
      }

      if (isDone) {
        controller.close();
        return;
      }

      // Mode 3: Polling (Guaranteed Path)
      console.log(`[STREAM ORCHESTRATOR] Transport Phase 3: Polling guaranteed fallback for ${requestId} at index ${lastIndex}`);
      const pollStartedMs = Date.now();
      const MAX_POLL_MS = 15 * 60 * 1000;
      while (!isDone) {
         if (Date.now() - pollStartedMs > MAX_POLL_MS) {
           enqueueSse("error", {
             code: "POLL_TIMEOUT",
             message: "Stream polling timed out.",
           });
           isDone = true;
           break;
         }
         try {
           const pollResponse = await fetch(`${API_BASE_URL}/chat/result/${requestId}?last_index=${lastIndex}`, {
               headers: streamHeaders,
           });
           if (pollResponse.status === 401 || pollResponse.status === 403) {
             enqueueSse("error", {
               code: "AUTH_POLL",
               message: "Authentication failed or result access denied.",
             });
             isDone = true;
             break;
           }
           if (pollResponse.ok) {
              const pollData = await pollResponse.json();
              
              if (pollData.events && pollData.events.length > 0) {
                 for (const ev of pollData.events) {
                    if (ev.type !== "keepalive") {
                      enqueueSse(ev.type, ev.data);
                    }
                 }
              }
              // Backend-authoritative cursor (includes keepalive indices).
              if (typeof pollData.next_index === "number" && Number.isFinite(pollData.next_index)) {
                 lastIndex = pollData.next_index;
              } else if (pollData.events && pollData.events.length > 0) {
                 lastIndex += pollData.events.length;
              }
              if (pollData.is_complete) {
                 isDone = true;
                 enqueueSse("done", {});
                 break;
              }
           }
         } catch (err) {
           console.warn(`[STREAM ORCHESTRATOR] Polling cycle warning (will retry implicitly):`, err);
         }
         // Reduced polling interval from 2000ms to 500ms for faster streaming
         await new Promise(r => setTimeout(r, 500));
      }
      
      controller.close();
    }
  });
}

export async function saveConversation(
  conversationId: string | null,
  name: string | null,
  lastModifiedTime?: number | null
): Promise<Conversation> {
  try {
    const loginId = getLoginId();
    const sessionId = getSessionId();
    const conversation: Conversation = {
      converse_id: conversationId || null,
      name: name,
      last_modified_time: lastModifiedTime || Date.now(),
      login_id: loginId,
      session_id: sessionId,
    };
    const url = `${API_BASE_URL}/save-conversation`;
    const headers = await buildHeaders();
    
    // Log request
    const headersObj = headers as Record<string, string>;
    console.log("[API REQUEST] saveConversation", {
      method: "POST",
      url,
      headers: { ...headersObj, Authorization: headersObj.Authorization ? "Bearer ***" : undefined },
      body: conversation,
    });
    
    const response = await fetch(url, {
      method: "POST",
      headers,
      body: JSON.stringify(conversation),
    });
    
    // Log response
    const responseData = await response.json().catch(() => null);
    console.log("[API RESPONSE] saveConversation", {
      status: response.status,
      statusText: response.statusText,
      headers: Object.fromEntries(response.headers.entries()),
      ok: response.ok,
      data: responseData,
    });
    if (!response.ok) {
      const errorText = await response.text().catch(() => "");
      throw await normalizeApiError(response);
    }
    return responseData as Conversation;
  } catch (error) {
    console.error("Error saving conversation:", error);
    throw error;
  }
}
/**
* List all conversations
* POST /list-conversations/{Conversation}
*
* Note: OpenAPI spec doesn't show requestBody, but we'll send Conversation with login_id and session_id
* to filter conversations for the current user/session.
*/
export async function listConversations(): Promise<Conversation[]> {
  try {
    const loginId = getLoginId();
    const sessionId = getSessionId();
    const conversation: Conversation = {
      converse_id: null,
      name: null,
      last_modified_time: null,
      login_id: loginId,
      session_id: sessionId,
    };
    const url = `${API_BASE_URL}/list-conversations`;
    const headers = await buildHeaders();
    
    // Log request
    const headersObj = headers as Record<string, string>;
    console.log("[API REQUEST] listConversations", {
      method: "POST",
      url,
      headers: { ...headersObj, Authorization: headersObj.Authorization ? "Bearer ***" : undefined },
      body: conversation,
    });
    
    const response = await fetch(url, {
      method: "POST",
      headers,
      body: JSON.stringify(conversation),
    });
    
    // Log response
    const data = await response.json().catch(() => null);
    console.log("[API RESPONSE] listConversations", {
      status: response.status,
      statusText: response.statusText,
      headers: Object.fromEntries(response.headers.entries()),
      ok: response.ok,
      data,
    });
    if (!response.ok) {
      const errorText = await response.text().catch(() => "");
      throw await normalizeApiError(response);
    }
    // Handle different response formats
    return Array.isArray(data) ? data : data.conversations || [];
  } catch (error) {
    console.error("Error listing conversations:", error);
    throw error;
  }
}
/**
* Message response from load-conversation API
*/
export interface LoadConversationMessage {
  message_id: string;
  text: string;
  content_type: string | null;
  content_key: ContentKey | null;
  role: "system" | "user" | "assistant";
  time_stamp: number;
}

/**
* Load a specific conversation by ID
* POST /load-conversation/{Conversation}
*
* @param conversationId - The conversation ID (converse_id) to load
* @returns Array of messages from the conversation (system messages are included but should be filtered out by caller)
*/
export async function loadConversation(conversationId: string): Promise<LoadConversationMessage[]> {
  try {
    const loginId = getLoginId();
    const sessionId = getSessionId();
    const conversation: Conversation = {
      converse_id: conversationId,
      name: "string", // Constant as per requirements
      last_modified_time: 0, // Constant as per requirements
      login_id: loginId,
      session_id: sessionId,
    };
    const url = `${API_BASE_URL}/load-conversation`;
    const headers = await buildHeaders();
    
    // Log request
    const headersObj = headers as Record<string, string>;
    console.log("[API REQUEST] loadConversation", {
      method: "POST",
      url,
      headers: { ...headersObj, Authorization: headersObj.Authorization ? "Bearer ***" : undefined },
      body: conversation,
    });
    
    const response = await fetch(url, {
      method: "POST",
      headers,
      body: JSON.stringify(conversation),
    });
    
    // Log response
    const messages = await response.json().catch(() => null);
    console.log("[API RESPONSE] loadConversation", {
      status: response.status,
      statusText: response.statusText,
      headers: Object.fromEntries(response.headers.entries()),
      ok: response.ok,
      data: messages,
    });
    if (!response.ok) {
      if (response.status === 404) {
        return [];
      }
      const errorText = await response.text().catch(() => "");
      throw await normalizeApiError(response);
    }
    // Ensure we return an array
    return Array.isArray(messages) ? messages : [];
  } catch (error) {
    console.error("Error loading conversation:", error);
    throw error;
  }
}
/**
* Clear conversation history
* POST /clear-conversation-history/{Conversation}
*
* @param conversationId - The conversation ID (converse_id) to clear
*/
export async function clearConversationHistory(conversationId: string): Promise<void> {
  try {
    const loginId = getLoginId();
    const sessionId = getSessionId();
    const conversation: Conversation = {
      converse_id: conversationId,
      name: null,
      last_modified_time: null,
      login_id: loginId,
      session_id: sessionId,
    };
    const url = `${API_BASE_URL}/clear-conversation-history`;
    const headers = await buildHeaders();
    
    // Log request
    const headersObj = headers as Record<string, string>;
    console.log("[API REQUEST] clearConversationHistory", {
      method: "POST",
      url,
      headers: { ...headersObj, Authorization: headersObj.Authorization ? "Bearer ***" : undefined },
      body: conversation,
    });
    
    const response = await fetch(url, {
      method: "POST",
      headers,
      body: JSON.stringify(conversation),
    });
    
    // Log response
    console.log("[API RESPONSE] clearConversationHistory", {
      status: response.status,
      statusText: response.statusText,
      headers: Object.fromEntries(response.headers.entries()),
      ok: response.ok,
    });
    if (!response.ok) {
      const errorText = await response.text().catch(() => "");
      throw await normalizeApiError(response);
    }
  } catch (error) {
    console.error("Error clearing conversation history:", error);
    throw error;
  }
}
/**
* Delete a conversation
* POST /delete-conversation/{Conversation}
*
* @param conversationId - The conversation ID (converse_id) to delete
*/
export async function deleteConversation(conversationId: string): Promise<void> {
  try {
    const loginId = getLoginId();
    const sessionId = getSessionId();
    const conversation: Conversation = {
      converse_id: conversationId,
      name: null,
      last_modified_time: null,
      login_id: loginId,
      session_id: sessionId,
    };
    const url = `${API_BASE_URL}/delete-conversation`;
    const headers = await buildHeaders();
    
    // Log request
    const headersObj = headers as Record<string, string>;
    console.log("[API REQUEST] deleteConversation", {
      method: "POST",
      url,
      headers: { ...headersObj, Authorization: headersObj.Authorization ? "Bearer ***" : undefined },
      body: conversation,
    });
    
    const response = await fetch(url, {
      method: "POST",
      headers,
      body: JSON.stringify(conversation),
    });
    
    // Log response
    console.log("[API RESPONSE] deleteConversation", {
      status: response.status,
      statusText: response.statusText,
      headers: Object.fromEntries(response.headers.entries()),
      ok: response.ok,
    });
    if (!response.ok) {
      const errorText = await response.text().catch(() => "");
      throw await normalizeApiError(response);
    }
  } catch (error) {
    console.error("Error deleting conversation:", error);
    throw error;
  }
}
/**
* Upload file response from backend
*/
export interface UploadFileApiResponse {
  message?: string;
  [key: string]: any;
}
/**
* Validation error detail from backend
*/
export interface ValidationErrorDetail {
  loc: (string | number)[];
  msg: string;
  type: string;
}
/**
* Validation error response from backend (422)
*/
export interface ValidationErrorResponse {
  detail: ValidationErrorDetail[];
}
/**
* Upload a file
* POST /infra/uploadfile
*
* Required query parameters: user_id, session_id, usecase_id, filename
* Request body: multipart/form-data with uploaded_file field
*
* @param file - The file to upload
* @param userId - Optional user ID (defaults to login_id from localStorage)
* @param sessionId - Optional session ID (defaults to session_id from localStorage)
*/
export async function uploadFile(
  file: File,
  userId?: string,
  sessionId?: string
): Promise<UploadFileApiResponse> {
  try {
    const formData = new FormData();
    formData.append("uploaded_file", file);
    const headers: Record<string, string> = {};
    const token = await getAuthToken();
    if (token) {
      headers["Authorization"] = `Bearer ${token}`;
    }
    // Don't set Content-Type for FormData, browser will set it with boundary
    // Get user_id and session_id from parameters or use defaults
    const user = userId || getLoginId();
    const session = sessionId || getSessionId();
    // Build URL with required query parameters
    const url = new URL(`${API_BASE_URL}/infra/uploadfile`);
    url.searchParams.append("user_id", user);
    url.searchParams.append("session_id", session);
    url.searchParams.append("usecase_id", "chat");
    url.searchParams.append("filename", file.name);

    // Log request with sanitized filename to prevent log injection
    const headersObj = headers as Record<string, string>;
    const sanitizedFilename = sanitizeForLogging(file.name);
    console.log("[API REQUEST] uploadFile", {
      method: "POST",
      url: url.toString(),
      headers: { ...headersObj, Authorization: headersObj.Authorization ? "Bearer ***" : undefined },
      file: {
        name: sanitizedFilename,
        size: file.size,
        type: file.type,
      },
      queryParams: {
        user_id: user,
        session_id: session,
        usecase_id: "chat",
        filename: sanitizedFilename,
      },
    });

    const response = await fetch(url.toString(), {
      method: "POST",
      headers,
      body: formData,
    });
    
    // Log response
    console.log("[API RESPONSE] uploadFile", {
      status: response.status,
      statusText: response.statusText,
      headers: Object.fromEntries(response.headers.entries()),
      ok: response.ok,
    });

    //  const response = await fetch(`/api/uploadFile?user_id=${user}&session_id=${session}&usecase_id=chat&filename=${file.name}`, {
    //     method: "POST",
    //     headers: { "Content-Type": "application/json" },
    //     body: formData,
    //   });

    // Handle 422 Validation Error
    if (response.status === 422) {
      let errorMessage = "Validation error occurred";
      try {
        const errorData: ValidationErrorResponse = await response.json();
        if (errorData.detail && errorData.detail.length > 0) {
          errorMessage = errorData.detail.map((err) => err.msg).join(", ");
        }
      } catch (parseError) {
        // If JSON parsing fails, use default message
        const errorText = await response.text().catch(() => "");
        if (errorText) {
          errorMessage = errorText;
        }
      }
      throw new Error(errorMessage);
    }
    // Handle other non-200 responses
    if (!response.ok) {
      const errorText = await response.text().catch(() => "");
      throw await normalizeApiError(response);
    }
    // Handle 200 success response
    const data: UploadFileApiResponse = await response.json();
    console.log("[API RESPONSE] uploadFile - data:", data);
    return data;
  } catch (error) {
    console.error("Error uploading file:", error);
    throw error;
  }
}
/**
* Health check
* GET /health
*/
export async function healthCheck(): Promise<HealthResponse> {
  try {
    // For GET requests, we don't need Content-Type header
    // This avoids CORS preflight (OPTIONS) requests
    // Simple GET requests without custom headers don't trigger preflight
    const url = `${API_BASE_URL}/health`;
    
    // Log request
    console.log("[API REQUEST] healthCheck", {
      method: "GET",
      url,
      mode: "cors",
      credentials: "omit",
    });
    
    const response = await fetch(url, {
      method: "GET",
      // No headers to avoid CORS preflight
      mode: "cors",
      credentials: "omit", // Don't send cookies to avoid preflight
    });
    
    // Log response
    console.log("[API RESPONSE] healthCheck", {
      status: response.status,
      statusText: response.statusText,
      headers: Object.fromEntries(response.headers.entries()),
      ok: response.ok,
    });
    if (!response.ok) {
      throw new Error(`Health check API error: ${response.status} ${response.statusText}`);
    }
    // If we get 200 status, try to read the response
    // If reading fails due to CORS, still consider it healthy (server is responding)
    try {
      // Check if response has content-type header
      const contentType = response.headers.get("content-type");
      // Try to read the response - handle both JSON and text responses
      let data: any;
      if (contentType && contentType.includes("application/json")) {
        // Response claims to be JSON, try to parse it
        try {
          data = await response.json();
        } catch (jsonError) {
          // If JSON parsing fails, status is 200, so consider it healthy
          console.warn("Health check: Failed to parse as JSON, but status is 200");
          return { response: "pong" };
        }
      } else {
        // Not JSON, read as text
        const text = await response.text();
  
        // Try to parse as JSON if it looks like JSON
        try {
          data = JSON.parse(text);
        } catch {
          // Not JSON, but status is 200, so consider healthy
          return { response: "pong" };
        }
      }
      // Validate response structure
      if (!data || typeof data !== "object") {
        // Status is 200, so consider it healthy
        return { response: "pong" };
      }
      // Return the parsed data (should have response: "pong")
      console.log("[API RESPONSE] healthCheck - data:", data);
      return data as HealthResponse;
    } catch (readError) {
      // If we can't read the response body (CORS issue), but status is 200,
      // still consider the API healthy - server is responding
      console.warn("Health check: Cannot read response body (possible CORS issue), but status is 200. Considering API healthy.");
      return { response: "pong" };
    }
  } catch (error) {
    // Log more details for debugging
    if (error instanceof TypeError) {
      if (error.message.includes("fetch") || error.message.includes("network")) {
        console.error("Health check failed - network error. Server needs to allow requests from:", window.location.origin);
      } else if (error.message.includes("JSON")) {
        console.error("Health check failed - invalid JSON response");
      }
    }
    console.error("Error checking health:", error);
    throw error;
  }
}

// ── Diff API Types and Functions ──────────────────────────────────────────────────

/**
 * Character-level segment in a modified line (backend response format).
 * Status values: "equal", "insert", "delete"
 */
export interface DiffSegment {
  text: string;
  status: "equal" | "insert" | "delete";
}

/**
 * Single line in the diff output (backend response format).
 */
export interface DiffLine {
  line_type: "unchanged" | "added" | "removed" | "modified";
  original_text?: string;
  original_line_num?: number;
  original_segments?: DiffSegment[];
  changed_text?: string;
  changed_line_num?: number;
  changed_segments?: DiffSegment[];
}

/**
 * Statistics about the diff result (backend response format).
 */
export interface DiffStatistics {
  total_original: number;
  total_changed: number;
  added: number;
  removed: number;
  modified: number;
  unchanged: number;
}

/**
 * Request body for diff comparison (backend expects: original, changed).
 */
export interface DiffRequest {
  original: string;
  changed: string;
}

/**
 * Client-side diff result structure
 */
export interface DiffResult {
  original_text: string;
  modified_text: string;
  diff_lines: Array<{
    line_number: number;
    original_line: string;
    modified_line: string;
    is_unchanged: boolean;
    is_added: boolean;
    is_removed: boolean;
  }>;
  stats: {
    total_lines: number;
    unchanged_lines: number;
    added_lines: number;
    removed_lines: number;
    total_chars: number;
    unchanged_chars: number;
    added_chars: number;
    removed_chars: number;
  };
}

/**
 * Response from diff comparison (backend format).
 */
export interface DiffResponse {
  success: boolean;
  lines: DiffLine[];
  statistics: DiffStatistics;
}

/**
 * Compare two texts using backend API and return VSCode/Git-style diff.
 * POST /apex-backend/diff/compare
 *
 * @param original - The original text/code
 * @param changed - The changed text/code
 * @returns DiffResponse with lines and statistics
 */
export async function compareTextDiff(
  original: string,
  changed: string
): Promise<DiffResponse> {
  try {
    const url = `${API_BASE_URL}/apex-backend/diff/compare`;
    const headers = await buildHeaders();
    
    console.log("[API REQUEST] compareTextDiff", {
      method: "POST",
      url,
      headers: { ...headers, Authorization: headers.Authorization ? "Bearer ***" : undefined },
      body: { original, changed },
    });
    
    const response = await fetch(url, {
      method: "POST",
      headers,
      body: JSON.stringify({ original, changed }),
    });
    
    // Log response
    console.log("[API RESPONSE] compareTextDiff", {
      status: response.status,
      statusText: response.statusText,
      ok: response.ok,
    });
    
    if (!response.ok) {
      throw await normalizeApiError(response);
    }
    
    const data: DiffResponse = await response.json();
    return data;
  } catch (error) {
    console.error("Error comparing text diff:", error);
    throw error;
  }
}
/**
 * Client-side fallback diff implementation
 * Uses simple line-by-line comparison when backend is unavailable
 */
function computeClientSideDiff(originalText: string, modifiedText: string): DiffResult {
  const originalLines = originalText.split('\n');
  const modifiedLines = modifiedText.split('\n');

  const diff_lines = [];
  let line_number = 1;

  // Simple line-by-line comparison
  const maxLines = Math.max(originalLines.length, modifiedLines.length);

  for (let i = 0; i < maxLines; i++) {
    const originalLine = i < originalLines.length ? originalLines[i] : '';
    const modifiedLine = i < modifiedLines.length ? modifiedLines[i] : '';

    if (originalLine === modifiedLine) {
      diff_lines.push({
        line_number: line_number,
        original_line: originalLine,
        modified_line: modifiedLine,
        is_unchanged: true,
        is_added: false,
        is_removed: false,
      });
    } else {
      diff_lines.push({
        line_number: line_number,
        original_line: originalLine,
        modified_line: modifiedLine,
        is_unchanged: false,
        is_added: modifiedLine !== '',
        is_removed: originalLine !== '',
      });
    }
    line_number++;
  }

  return {
    original_text: originalText,
    modified_text: modifiedText,
    diff_lines: diff_lines,
    stats: {
      total_lines: diff_lines.length,
      unchanged_lines: diff_lines.filter(line => line.is_unchanged).length,
      added_lines: diff_lines.filter(line => line.is_added && !line.is_removed).length,
      removed_lines: diff_lines.filter(line => line.is_removed && !line.is_added).length,
      total_chars: originalText.length + modifiedText.length,
      unchanged_chars: 0, // Simplified for client-side
      added_chars: modifiedText.length - originalText.length,
      removed_chars: originalText.length - modifiedText.length,
    },
  };
}

/**
* Helper function to parse streaming chat response
* Converts ReadableStream to async iterator for easier consumption
* Handles multiple formats: agent SSE (event:/data: blocks), legacy SSE, JSON lines, and plain text
*/
export async function* parseChatStream(
  stream: ReadableStream<Uint8Array>
): AsyncGenerator<ChatStreamChunk, void, unknown> {
  const reader = stream.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let mode: "unknown" | "sse_agent" | "plain" | "legacy_sse" = "unknown";
  let currentEvent = "token";

  /** Split one SSE message from buffer, or return null if no full delimiter yet. */
  function takeNextSseBlock(buf: string): { block: string; rest: string } | null {
    const rnrn = buf.indexOf("\r\n\r\n");
    const nn = buf.indexOf("\n\n");
    let end = -1;
    let sepLen = 0;
    if (rnrn === -1 && nn === -1) {
      return null;
    }
    if (nn === -1 || (rnrn !== -1 && rnrn < nn)) {
      end = rnrn;
      sepLen = 4;
    } else {
      end = nn;
      sepLen = 2;
    }
    const block = buf.slice(0, end);
    const rest = buf.slice(end + sepLen);
    return { block, rest };
  }

  const yieldSseBlock = function* (block: string): Generator<ChatStreamChunk, void, unknown> {
    let ev = "token";
    let dataLine: string | null = null;
    const rawLines = block.includes("\r\n") ? block.split("\r\n") : block.split("\n");
    for (const line of rawLines) {
      const L = line.replace(/\r$/, "").trimEnd();
      if (L.startsWith("event:")) {
        ev = L.slice(6).trim();
      } else if (L.startsWith("data:")) {
        dataLine = L.slice(5).trim();
      }
    }
    if (dataLine === null) {
      return;
    }
    try {
      const data = JSON.parse(dataLine) as Record<string, unknown>;
      yield { agent: true, eventType: ev, data };
    } catch {
      yield { agent: true, eventType: ev, data: { raw: dataLine } };
    }
  };

  function* flushSseBuffer(buf: string): Generator<ChatStreamChunk, void, unknown> {
    let rest = buf;
    for (;;) {
      const taken = takeNextSseBlock(rest);
      if (!taken) {
        break;
      }
      rest = taken.rest;
      const trimmed = taken.block.trim();
      if (trimmed) {
        for (const ev of yieldSseBlock(trimmed)) {
          yield ev;
        }
      }
    }
    const tail = rest.trim();
    if (tail) {
      for (const ev of yieldSseBlock(tail)) {
        yield ev;
      }
    }
  }

  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) {
        if (mode === "sse_agent" && buffer.length) {
          for (const ev of flushSseBuffer(buffer)) {
            yield ev;
          }
        } else if (buffer.trim() && mode === "plain") {
          yield { content: buffer, done: true };
        } else if (buffer.trim()) {
          try {
            const data = JSON.parse(buffer);
            yield { content: (data as { content?: string }).content ?? "", done: true };
          } catch {
            yield { content: buffer, done: true };
          }
        }
        yield { content: "", done: true };
        break;
      }

      const chunk = decoder.decode(value, { stream: true });

      if (mode === "unknown") {
        const t = chunk.trimStart();
        const looksSse =
          chunk.includes("event:") ||
          chunk.includes("event:\r") ||
          t.startsWith("event:") ||
          t.startsWith("data:");
        if (looksSse) {
          mode = "sse_agent";
        } else if (
          !chunk.includes("data: ") &&
          !chunk.includes("data:\r") &&
          !t.startsWith("{") &&
          !t.startsWith("[")
        ) {
          mode = "plain";
        } else {
          mode = "legacy_sse";
        }
      }

      if (mode === "plain") {
        yield { content: chunk, done: false };
        continue;
      }

      if (mode === "sse_agent") {
        buffer += chunk;
        for (;;) {
          const taken = takeNextSseBlock(buffer);
          if (!taken) {
            break;
          }
          buffer = taken.rest;
          const trimmed = taken.block.trim();
          if (trimmed) {
            for (const ev of yieldSseBlock(trimmed)) {
              yield ev;
            }
          }
        }
        continue;
      }

      buffer += chunk;
      const lines = buffer.split("\n");
      buffer = lines.pop() || "";
      for (const line of lines) {
        if (line.startsWith("event: ")) {
          currentEvent = line.slice(7).trim();
        } else if (line.startsWith("data: ")) {
          try {
            const data = JSON.parse(line.slice(6));
            yield { agent: true, eventType: currentEvent, data: data as Record<string, unknown> };
          } catch {
            yield { content: line.slice(6), done: false };
          }
          currentEvent = "token";
        } else if (line.trim()) {
          try {
            const data = JSON.parse(line);
            yield { content: (data as { content?: string }).content ?? "", done: !!(data as { done?: boolean }).done };
          } catch {
            yield { content: line, done: false };
          }
        }
      }
    }
  } finally {
    reader.releaseLock();
  }
}
