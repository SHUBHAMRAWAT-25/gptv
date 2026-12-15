// Helper functions for client-side API calls
// These functions get user session info from localStorage and call Next.js API routes

import { NULL_SESSION_UUID } from "@/lib/constants/constants";

// Helper function to generate UUID v4
function generateUUID(): string {
  if (typeof crypto !== "undefined" && crypto.randomUUID) {
    return crypto.randomUUID();
  }
  // Fallback: use crypto.getRandomValues for cryptographic randomness
  const bytes = new Uint8Array(16);
  crypto.getRandomValues(bytes);
  bytes[6] = (bytes[6] & 0x0f) | 0x40; // version 4
  bytes[8] = (bytes[8] & 0x3f) | 0x80; // variant bits
  const hex = Array.from(bytes).map((b) => b.toString(16).padStart(2, "0")).join("");
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
}

// Last resolved login ID for getLoginIdSync only (updated on each successful fetch).
let loginIdCache: string | null = null;
/** True after the browser has completed a /api/user fetch (success or failure). */
let loginIdFetchResolved = false;
/** Dedupe parallel getLoginId() calls only — do not reuse across time, so WFA/cookie changes refetch. */
let loginIdPromise: Promise<string | null> | null = null;

/**
 * Gets the login ID from WFA header via API route (`/api/user`).
 * Returns a non-empty string when the proxy provided a user; returns `null` when `loginId` is
 * missing (null/empty), the response is not OK, or the request fails.
 * Parallel calls share one in-flight fetch; a later call always hits the API again
 * (needed when dev cookie / X-Proxy-Remote-User changes without full reload).
 */
export async function getLoginId(): Promise<string | null> {
  if (typeof window === "undefined") {
    return "other";
  }

  if (loginIdPromise) {
    return loginIdPromise;
  }

  // Log request
  console.log("[API REQUEST] getLoginId -> /api/user", {
    method: 'GET',
    url: '/api/user',
  });

  loginIdFetchResolved = false;

  loginIdPromise = fetch("/api/user", { cache: "no-store" })
    .then(async (response) => {
      try {
        const data = await response.json();

        // Log response
        console.log("[API RESPONSE] getLoginId -> /api/user", {
          status: response.status,
          statusText: response.statusText,
          ok: response.ok,
          data,
        });

        if (response.ok) {
          const raw = data.loginId;
          if (raw != null && typeof raw === "string" && raw.trim() !== "") {
            const loginId = raw.trim();
            loginIdCache = loginId;
            return loginId;
          }
          loginIdCache = null;
          return null;
        }
        loginIdCache = null;
        return null;
      } catch (error) {
        console.error("Error parsing login ID response:", error);
        loginIdCache = null;
        return null;
      }
    })
    .catch((error) => {
      console.error("Error fetching login ID:", error);
      loginIdCache = null;
      return null;
    })
    .finally(() => {
      loginIdFetchResolved = true;
      loginIdPromise = null;
    });

  return loginIdPromise;
}

/**
 * Synchronous version that returns cached login ID or fallback.
 * Use this when you need immediate access without waiting for API.
 * For first-time access, prefer the async getLoginId().
 * After a resolved fetch with no user, returns "" (see app Providers gate).
 */
export function getLoginIdSync(): string {
  if (typeof window === "undefined") {
    return "other";
  }
  if (!loginIdFetchResolved) {
    return "other";
  }
  if (loginIdCache == null || loginIdCache === "") {
    return "";
  }
  return loginIdCache;
}

/**
 * Clears the login ID cache (useful for testing or logout)
 */
export function clearLoginIdCache(): void {
  loginIdCache = null;
  loginIdPromise = null;
  loginIdFetchResolved = false;
}

export function getSessionId(): string {
  if (typeof window === "undefined") {
    return NULL_SESSION_UUID;
  }
  let sessionId = localStorage.getItem("session_id");
  if (!sessionId) {
    sessionId = generateUUID();
    localStorage.setItem("session_id", sessionId);
  }
  return sessionId;
}

/**
 * Creates a new session ID and stores it in localStorage.
 * This should be called when starting a new chat session.
 */
export function createNewSessionId(): string {
  if (typeof window === "undefined") {
    return NULL_SESSION_UUID;
  }
  const newSessionId = generateUUID();
  localStorage.setItem("session_id", newSessionId);
  return newSessionId;
}

/** Re-send a message that already has backend file ids (no re-upload). */
export type ResumeAttachmentPayload = {
  ids: string[];
  names: string[];
  contentTypes?: string[];
};

/**
 * Extracts the backend file/document id from an upload API response body.
 * Backends may return `id`, `file_id`, etc.
 */
export function fileIdFromUploadPayload(data: unknown, fallback: string): string {
  if (data == null || typeof data !== "object") {
    return fallback;
  }
  const d = data as Record<string, unknown>;
  for (const key of ["id", "file_id", "fileId", "document_id"] as const) {
    const v = d[key];
    if (typeof v === "string" && v.length > 0) {
      return v;
    }
  }
  return fallback;
}

/**
 * PDF Generation Utilities
 *
 * These functions provide client-side PDF generation capabilities
 * using the browser's built-in print-to-PDF functionality and jsPDF library.
 */

/**
 * Generate a PDF from text content
 *
 * @param text - Text content to convert to PDF
 * @param filename - Filename for the PDF (default: 'document.pdf')
 * @returns Promise with PDF blob and URL
 */
export async function generatePdfFromText(
  text: string,
  filename: string = 'document.pdf'
): Promise<{ blob: Blob; url: string }> {
  if (typeof window === 'undefined') {
    throw new Error('PDF generation is only available in the browser');
  }

  if (!text || text.trim() === '') {
    throw new Error('Content cannot be empty');
  }

  console.log('[API REQUEST] generatePdfFromText', {
    method: 'POST',
    url: '/api/generate-pdf',
    contentLength: text.length,
  });

  try {
    // Import jsPDF dynamically to avoid bundle size impact
    const { jsPDF } = await import('jspdf');

    // Create PDF
    const pdf = new jsPDF({
      orientation: 'portrait',
      unit: 'mm',
      format: 'a4',
    });

    // Set font and spacing
    pdf.setFont('helvetica');
    pdf.setFontSize(12);
    pdf.setLineHeightFactor(1.5);

    // Add title
    const title = filename.replace('.pdf', '');
    pdf.setFont('helvetica', 'bold');
    pdf.setFontSize(14);
    pdf.text(title, 10, 10);
    pdf.setFont('helvetica', 'normal');
    pdf.setFontSize(12);

    // Add content with proper line breaks
    const lines = pdf.splitTextToSize(text, 180);
    let yPosition = 25;

    for (let i = 0; i < lines.length; i++) {
      pdf.text(lines[i], 10, yPosition);
      yPosition += 6;

      // Add page break if content exceeds page
      if (yPosition > 280) {
        pdf.addPage();
        yPosition = 20;
      }
    }

    // Add page numbers
    const totalPages = pdf.getNumberOfPages();
    for (let i = 1; i <= totalPages; i++) {
      pdf.setPage(i);
      pdf.setFontSize(8);
      pdf.text(`Page ${i} of ${totalPages}`, pdf.internal.pageSize.width - 30, pdf.internal.pageSize.height - 10);
    }

    // Create blob and URL
    const pdfBytes = pdf.output('arraybuffer');
    const blob = new Blob([pdfBytes], { type: 'application/pdf' });
    const url = URL.createObjectURL(blob);

    console.log('[API RESPONSE] generatePdfFromText', {
      status: 'success',
      filename,
      size: blob.size,
    });

    return { blob, url };
  } catch (error) {
    console.error('Error generating PDF:', error);
    const errorMessage = error instanceof Error ? error.message : 'Unknown error';
    throw new Error(`PDF generation failed: ${errorMessage}`);
  }
}

/**
 * Download a PDF file
 *
 * @param text - Text content to convert to PDF
 * @param filename - Filename for the PDF (default: 'document.pdf')
 */
export async function downloadPdf(
  text: string,
  filename: string = 'document.pdf'
): Promise<void> {
  if (typeof window === 'undefined') {
    throw new Error('PDF download is only available in the browser');
  }

  try {
    const { blob, url } = await generatePdfFromText(text, filename);

    // Create download link
    const a = document.createElement('a') as HTMLAnchorElement;
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();

    // Clean up
    setTimeout(() => {
      document.body.removeChild(a);
      URL.revokeObjectURL(url);
    }, 100);

    console.log('[API EVENT] PDF downloaded', { filename, size: blob.size });
  } catch (error) {
    console.error('Error downloading PDF:', error);
    throw error;
  }
}

/**
 * Generate PDF and return URL for preview in iframe
 *
 * @param text - Text content to convert to PDF
 * @param filename - Filename for the PDF (default: 'document.pdf')
 * @returns Promise with PDF URL for iframe
 */
export async function previewPdfInIframe(
  text: string,
  filename: string = 'document.pdf'
): Promise<string> {
  if (typeof window === 'undefined') {
    throw new Error('PDF preview is only available in the browser');
  }

  try {
    const { url } = await generatePdfFromText(text, filename);
    return url;
  } catch (error) {
    console.error('Error generating PDF for preview:', error);
    throw error;
  }
}

/**
 * Clean up PDF URLs and blobs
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
 * Generate HTML content for PDF printing
 *
 * @param text - Text content
 * @param filename - Filename for the PDF
 * @returns HTML content for PDF generation
 */
export function createHtmlForPdf(
  text: string,
  filename: string = 'document.pdf'
): string {
  const title = filename.replace('.pdf', '');
  const escapedContent = text
    .replace(/&/g, '&')
    .replace(/</g, '<')
    .replace(/>/g, '>')
    .replace(/"/g, '"')
    .replace(/'/g, '');

  return `
<!DOCTYPE html>
<html>
<head>
  <meta charset="UTF-8">
  <title>${title}</title>
  <style>
    body {
      font-family: Arial, sans-serif;
      line-height: 1.6;
      margin: 0;
      padding: 20px;
      color: #333;
    }
    h1 {
      color: #2c3e50;
      border-bottom: 2px solid #3498db;
      padding-bottom: 10px;
    }
    pre {
      background: #f4f4f4;
      padding: 10px;
      border-radius: 5px;
      overflow-x: auto;
    }
    code {
      font-family: 'Courier New', monospace;
      background: #f4f4f4;
      padding: 2px 4px;
      border-radius: 3px;
    }
    blockquote {
      border-left: 4px solid #3498db;
      padding-left: 15px;
      margin-left: 0;
      color: #555;
    }
  </style>
</head>
<body>
  <h1>${title}</h1>
  <div>${escapedContent}</div>
</body>
</html>
`;
}

/**
 * Generate PDF using browser's print-to-PDF capability
 *
 * @param text - Text content
 * @param filename - Filename for the PDF
 */
export function printToPdf(
  text: string,
  filename: string = 'document.pdf'
): void {
  if (typeof window === 'undefined') {
    throw new Error('Print to PDF is only available in the browser');
  }

  const htmlContent = createHtmlForPdf(text, filename);
  const printWindow = window.open('', '_blank');

  if (!printWindow) {
    throw new Error('Popup blocked. Please allow popups for this site.');
  }

  printWindow.document.write(htmlContent);
  printWindow.document.close();

  // Wait for content to load, then trigger print
  setTimeout(() => {
    printWindow.print();
  }, 500);
}
