/**
 * Backend PDF Service
 *
 * This module provides utilities for generating PDFs on the backend
 * and handling the response from the server.
 *
 * Replaces the frontend-based PDF generation with server-side processing
 * for better reliability, formatting, and air-gapped compatibility.
 */

// Import API base URL from config
let API_BASE_URL: string;

// Try to import from config, fall back to localhost
try {
  const { API_BASE_URL: importedApiBaseUrl } = require('@/config/api');
  API_BASE_URL = importedApiBaseUrl || 'http://localhost:8000';
} catch (error) {
  // Fallback for development/testing
  API_BASE_URL = 'http://localhost:8000';
  console.warn('Could not import API_BASE_URL from config, using fallback:', API_BASE_URL);
}

/**
 * Generate PDF from markdown content using backend service
 *
 * @param content - Markdown content to convert to PDF
 * @param title - Optional title for the PDF
 * @param filename - Optional filename for the PDF
 * @returns Promise with PDF blob and filename
 */
export async function generatePdfFromBackend(
  content: string,
  title?: string,
  filename?: string
): Promise<{ blob: Blob; filename: string }> {
  if (!content || content.trim() === '') {
    console.error('PDF generation aborted: Content is empty');
    throw new Error('Content cannot be empty');
  }

  console.log('📄 PDF Generation Started - Sending request to backend');
  console.log('   API Endpoint:', `${API_BASE_URL}/generate-pdf`);
  console.log('   Content length:', content.length, 'characters');
  console.log('   Title:', title || '(none)');
  console.log('   Filename:', filename || '(auto-generated)');

  try {
    // Call backend API to generate PDF
    const response = await fetch(`${API_BASE_URL}/generate-pdf`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
      },
      body: JSON.stringify({
        content,
        title,
        filename,
      }),
    });

    if (!response.ok) {
      console.error('❌ PDF generation failed - Backend returned error status:', response.status);
      const errorData = await response.json().catch(() => ({}));
      console.error('   Error details:', errorData);
      throw new Error(
        errorData.message || `PDF generation failed: ${response.status}`
      );
    }

    console.log('✅ PDF generation successful - Received response from backend');

    // Get the filename from headers or use default
    const contentDisposition = response.headers.get('Content-Disposition');
    let finalFilename = filename || 'document.pdf';

    if (contentDisposition) {
      const filenameMatch = contentDisposition.match(/filename="?(.+)"?/);
      if (filenameMatch && filenameMatch[1]) {
        finalFilename = filenameMatch[1];
      }
    }

    console.log('   Generated filename:', finalFilename);

    // Get the blob from the response
    const blob = await response.blob();

    console.log('   PDF size:', blob.size, 'bytes');

    return {
      blob,
      filename: finalFilename,
    };
  } catch (error) {
    console.error('❌ PDF generation failed:', error);
    throw error;
  }
}

/**
 * Download PDF from backend
 *
 * @param content - Markdown content to convert to PDF
 * @param title - Optional title for the PDF
 * @param filename - Optional filename for the PDF
 */
export async function downloadPdfFromBackend(
  content: string,
  title?: string,
  filename?: string
): Promise<void> {
  const { blob, filename: finalFilename } = await generatePdfFromBackend(
    content,
    title,
    filename
  );

  // Create download link
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = finalFilename;
  document.body.appendChild(link);
  link.click();

  // Clean up
  setTimeout(() => {
    document.body.removeChild(link);
    URL.revokeObjectURL(url);
  }, 100);
}

/**
 * Preview PDF in iframe
 *
 * @param content - Markdown content to convert to PDF
 * @param title - Optional title for the PDF
 * @returns Promise with PDF URL for iframe
 */
export async function previewPdfInIframe(
  content: string,
  title?: string
): Promise<string> {
  const { blob } = await generatePdfFromBackend(content, title);
  return URL.createObjectURL(blob);
}

/**
 * Create PDF download button component
 *
 * @param content - Markdown content to convert to PDF
 * @param title - Optional title for the PDF
 * @param filename - Optional filename for the PDF
 * @param onSuccess - Callback when download is initiated
 * @param onError - Callback when error occurs
 * @returns Button HTML and download function
 */
export function createPdfDownloadButton(
  content: string,
  title?: string,
  filename?: string,
  onSuccess?: () => void,
  onError?: (error: Error) => void
): {
  buttonHtml: string;
  download: () => Promise<void>;
} {
  const download = async () => {
    try {
      await downloadPdfFromBackend(content, title, filename);
      onSuccess?.();
    } catch (error) {
      onError?.(error as Error);
    }
  };

  const buttonHtml = `
    <button
      onclick="window.generatePdfDownload('${content.replace(/'/g, "\\'")}', '${title || ''}', '${filename || ''}')"
      style="
        padding: 8px 16px;
        background: #6366f1;
        color: white;
        border: none;
        border-radius: 4px;
        cursor: pointer;
        font-size: 14px;
        font-weight: 500;
        transition: background 0.2s;
      "
      onmouseover="this.style.background='#5856eb'"
      onmouseout="this.style.background='#6366f1'"
    >
      <svg width="16" height="16" viewBox="0 0 24 24" fill="none" style="margin-right: 8px;">
        <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>
        <polyline points="7 10 12 15 17 10" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>
        <line x1="12" y1="15" x2="12" y2="21" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>
      </svg>
      Download PDF
    </button>
  `;

  return {
    buttonHtml,
    download,
  };
}

/**
 * Create PDF preview button component
 *
 * @param content - Markdown content to convert to PDF
 * @param title - Optional title for the PDF
 * @param onSuccess - Callback when preview is ready
 * @param onError - Callback when error occurs
 * @returns Button HTML and preview function
 */
export function createPdfPreviewButton(
  content: string,
  title?: string,
  onSuccess?: (pdfUrl: string) => void,
  onError?: (error: Error) => void
): {
  buttonHtml: string;
  preview: () => Promise<string>;
} {
  const preview = async () => {
    try {
      const pdfUrl = await previewPdfInIframe(content, title);
      onSuccess?.(pdfUrl);
      return pdfUrl;
    } catch (error) {
      onError?.(error as Error);
      throw error;
    }
  };

  const buttonHtml = `
    <button
      onclick="window.generatePdfPreview('${content.replace(/'/g, "\\'")}', '${title || ''}')"
      style="
        padding: 8px 16px;
        background: #10b981;
        color: white;
        border: none;
        border-radius: 4px;
        cursor: pointer;
        font-size: 14px;
        font-weight: 500;
        margin-left: 8px;
        transition: background 0.2s;
      "
      onmouseover="this.style.background='#059669'"
      onmouseout="this.style.background='#10b981'"
    >
      <svg width="16" height="16" viewBox="0 0 24 24" fill="none" style="margin-right: 8px;">
        <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>
        <polyline points="14 2 14 8 20 8" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>
        <line x1="16" y1="13" x2="8" y2="13" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>
        <line x1="16" y1="17" x2="8" y2="17" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>
        <polyline points="10 9 9 9 8 9" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>
      </svg>
      Preview PDF
    </button>
  `;

  return {
    buttonHtml,
    preview,
  };
}

/**
 * Global functions for inline event handlers
 */
declare global {
  interface Window {
    generatePdfDownload: (
      content: string,
      title?: string,
      filename?: string
    ) => Promise<void>;
    generatePdfPreview: (content: string, title?: string) => Promise<string>;
  }
}

// Register global functions
window.generatePdfDownload = async (content, title, filename) => {
  await downloadPdfFromBackend(content, title, filename);
};

window.generatePdfPreview = async (content, title) => {
  return await previewPdfInIframe(content, title);
};

/**
 * PDF Generation Status
 */
export enum PdfGenerationStatus {
  IDLE = 'idle',
  GENERATING = 'generating',
  SUCCESS = 'success',
  ERROR = 'error',
}

/**
 * PDF Generation Result
 */
export interface PdfGenerationResult {
  status: PdfGenerationStatus;
  blob?: Blob;
  filename?: string;
  error?: Error;
  url?: string;
}