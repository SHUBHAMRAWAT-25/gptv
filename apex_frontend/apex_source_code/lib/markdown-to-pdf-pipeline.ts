/**
 * Markdown to PDF Pipeline
 *
 * This module implements the complete pipeline:
 * response -> markdown -> PDF generation -> storage -> frontend viewing
 *
 * Usage:
 * 1. Convert response to markdown
 * 2. Generate PDF from markdown
 * 3. Store PDF with proper path
 * 4. Provide frontend with view/download capabilities
 */

import { generateSmartFilename } from './filename-generator';
import { createPdfFromText } from './pdf-generator';

/**
 * Pipeline stage 1: Response to Markdown
 */
export function responseToMarkdown(response: any): string {
  // Convert response content to markdown format
  // Handle different response types (string, object, etc.)
  if (typeof response === 'string') {
    return response;
  }

  if (typeof response === 'object' && response.content) {
    return String(response.content);
  }

  // Default fallback
  return JSON.stringify(response, null, 2);
}

/**
 * Pipeline stage 2: Markdown to PDF
 */
export function markdownToPdf(markdownContent: string, filename?: string): {
  pdfBlob: Blob;
  pdfUrl: string;
  filename: string;
} {
  // Generate smart filename if not provided
  const defaultFilename = generateSmartFilename(
    markdownContent,
    'response_document.pdf'
  );
  const finalFilename = filename || defaultFilename;

  // Convert markdown to HTML (preserving all formatting)
  const htmlContent = convertMarkdownToHtml(markdownContent);

  // Generate PDF blob
  const pdfBlob = createPdfFromText(htmlContent, finalFilename);

  // Create object URL for frontend display
  const pdfUrl = URL.createObjectURL(pdfBlob);

  return {
    pdfBlob,
    pdfUrl,
    filename: finalFilename,
  };
}

/**
 * Pipeline stage 3: PDF Storage
 */
export function storePdf(
  pdfBlob: Blob,
  filename: string,
  storagePath: string = 'pdfs/'
): {
  filePath: string;
  downloadUrl: string;
} {
  // In a real implementation, this would upload to a server
  // For now, we simulate storage by creating a download URL

  // Create a unique filename with timestamp
  const timestamp = new Date().getTime();
  const uniqueFilename = `${storagePath}${timestamp}_${filename}`;

  // In a real app, you would:
  // 1. Upload the blob to a server
  // 2. Store the file path in a database
  // 3. Return the download URL

  // For demo purposes, return a simulated path
  return {
    filePath: uniqueFilename,
    downloadUrl: `/api/download-pdf?path=${encodeURIComponent(uniqueFilename)}`,
  };
}

/**
 * Complete pipeline: Response -> Markdown -> PDF -> Storage
 */
export function processResponseToPdf(
  response: any,
  customFilename?: string
): {
  markdown: string;
  pdfBlob: Blob;
  pdfUrl: string;
  filename: string;
  storage: {
    filePath: string;
    downloadUrl: string;
  };
} {
  // Stage 1: Response to Markdown
  const markdown = responseToMarkdown(response);

  // Stage 2: Markdown to PDF
  const { pdfBlob, pdfUrl, filename } = markdownToPdf(
    markdown,
    customFilename
  );

  // Stage 3: PDF Storage
  const storage = storePdf(pdfBlob, filename);

  return {
    markdown,
    pdfBlob,
    pdfUrl,
    filename,
    storage,
  };
}

/**
 * Helper: Convert markdown to HTML (preserving all formatting)
 */
function convertMarkdownToHtml(markdown: string): string {
  // Use a simple markdown parser to convert to HTML
  // In a real app, use a library like 'marked' or 'remarkable'
  // This is a simplified version that handles basic markdown

  let html = markdown;

  // Convert headers
  html = html.replace(/^# (.*$)/gm, '<h1>$1</h1>');
  html = html.replace(/^## (.*$)/gm, '<h2>$1</h2>');
  html = html.replace(/^### (.*$)/gm, '<h3>$1</h3>');
  html = html.replace(/^#### (.*$)/gm, '<h4>$1</h4>');
  html = html.replace(/^##### (.*$)/gm, '<h5>$1</h5>');
  html = html.replace(/^###### (.*$)/gm, '<h6>$1</h6>');

  // Convert bold and italic
  html = html.replace(/\*\*(.*?)\*\*/g, '<strong>$1</strong>');
  html = html.replace(/\*(.*?)\*/g, '<em>$1</em>');
  html = html.replace(/\*\*(.*?)\*\*/g, '<strong>$1</strong>');
  html = html.replace(/__(.*?)__/g, '<strong>$1</strong>');
  html = html.replace(/_(.*?)_/g, '<em>$1</em>');

  // Convert inline code
  html = html.replace(/`(.*?)`/g, '<code>$1</code>');

  // Convert code blocks
  html = html.replace(/```([\s\S]*?)```/g, '<pre><code>$1</code></pre>');

  // Convert unordered lists
  html = html.replace(/^\s*[-*+]\s+(.*$)/gm, '<li>$1</li>');
  html = html.replace(/(<li>.*<\/li>)+/g, '<ul>$&</ul>');

  // Convert ordered lists
  html = html.replace(/^\s*\d+\.\s+(.*$)/gm, '<li>$1</li>');
  html = html.replace(/(<li>.*<\/li>)+/g, '<ol>$&</ol>');

  // Convert blockquotes
  html = html.replace(/^\s*>+\s+(.*$)/gm, '<blockquote>$1</blockquote>');

  // Convert horizontal rules
  html = html.replace(/^\s*[-*_]{3,}\s*$/gm, '<hr/>');

  // Convert links
  html = html.replace(/\[(.*?)\]\((.*?)\)/g, '<a href="$2">$1</a>');

  // Convert images
  html = html.replace(/!\[(.*?)\]\((.*?)\)/g, '<img src="$2" alt="$1" />');

  // Wrap paragraphs
  html = html.replace(/(<\/[^>]+>|<[^>]+>|[^<>\n]+)\n+/g, '$1\n\n');
  html = html.replace(/\n{2,}/g, '</p><p>');
  html = html.replace(/^([^<].*?)$/gm, '<p>$1</p>');

  // Clean up
  html = html
    .replace(/<p><ul>/g, '<ul>')
    .replace(/<\/ul><\/p>/g, '</ul>')
    .replace(/<p><ol>/g, '<ol>')
    .replace(/<\/ol><\/p>/g, '</ol>')
    .replace(/<p><blockquote>/g, '<blockquote>')
    .replace(/<\/blockquote><\/p>/g, '</blockquote>')
    .replace(/<p><pre>/g, '<pre>')
    .replace(/<\/pre><\/p>/g, '</pre>')
    .replace(/<p><hr\/><\/p>/g, '<hr/>')
    .replace(/<p><h[1-6]>/g, '<h$1>')
    .replace(/<\/h[1-6]><\/p>/g, '</h$1>');

  return html.trim();
}

/**
 * Frontend utility: Create PDF view/download button
 */
export function createPdfViewButton(
  pdfUrl: string,
  filename: string,
  onClick: () => void
): {
  buttonHtml: string;
  downloadLink: string;
} {
  // Generate button HTML
  const buttonHtml = `
    <button
      onclick="${onClick.toString()}"
      style="
        padding: 8px 16px;
        background: #6366f1;
        color: white;
        border: none;
        border-radius: 4px;
        cursor: pointer;
        font-size: 14px;
      "
    >
      <svg width="16" height="16" viewBox="0 0 24 24" fill="none" style="margin-right: 8px;">
        <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>
        <polyline points="14,2 14,8 20,8" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>
        <line x1="16" y1="13" x2="8" y2="13" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>
        <line x1="16" y1="17" x2="8" y2="17" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>
        <polyline points="10,9 9,9 8,9" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>
      </svg>
      View PDF
    </button>
  `;

  // Generate download link
  const downloadLink = `
    <a
      href="${pdfUrl}"
      download="${filename}"
      style="display: inline-block; margin-left: 8px; color: #6366f1; text-decoration: none;"
    >
      <svg width="16" height="16" viewBox="0 0 24 24" fill="none" style="margin-right: 4px; vertical-align: middle;">
        <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>
        <polyline points="7 10 12 15 17 10" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>
        <line x1="12" y1="15" x2="12" y2="21" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>
      </svg>
      Download
    </a>
  `;

  return {
    buttonHtml,
    downloadLink,
  };
}
