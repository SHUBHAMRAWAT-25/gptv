/**
 * Simple PDF Generator
 * Creates valid PDF files using html2canvas + jsPDF hybrid approach
 */
/* global Blob, URL, document */

/**
 * Create a simple PDF from text content
 * This creates a valid PDF that works in all browsers including iframe preview
 * @param text - Text content
 * @param filename - Filename
 * @returns PDF blob
 */
export async function createFastPdfFromText(text: string, filename: string = 'document.pdf'): Promise<Blob> {
  // Filter text to show only main topic-related content
  const filteredText = filterPdfContent(text);

  // Create PDF using html2canvas + jsPDF hybrid approach
  return createPdfFromText(filteredText, filename);
}

/**
 * Create PDF from text using html2canvas + jsPDF hybrid approach
 * @param text - Text content
 * @param filename - Filename
 * @returns PDF blob
 */
async function createPdfFromText(text: string, filename: string = 'document.pdf'): Promise<Blob> {
  // Import libraries
  const { jsPDF } = require('jspdf');
  const html2canvas = require('html2canvas');

  // Create styled HTML content
  const htmlContent = createStyledHtml(text);

  // Create temporary div
  const tempDiv = document.createElement('div');
  tempDiv.innerHTML = htmlContent;
  tempDiv.style.position = 'absolute';
  tempDiv.style.left = '-9999px';
  tempDiv.style.top = '0';
  tempDiv.style.width = '800px';
  tempDiv.style.padding = '20px';
  document.body.appendChild(tempDiv);

  try {
    // Render to canvas
    const canvas = await html2canvas(tempDiv, {
      scale: 2,
      useCORS: true,
      logging: false,
      letterRendering: true,
      allowTaint: true
    });

    // Create PDF
    const pdf = new jsPDF('p', 'mm', 'a4');
    const imgData = canvas.toDataURL('image/png');

    // Add to PDF with proper scaling
    const imgWidth = 210; // A4 width in mm
    const imgHeight = canvas.height * imgWidth / canvas.width;
    pdf.addImage(imgData, 'PNG', 0, 0, imgWidth, imgHeight);

    // Return PDF as blob
    return pdf.output('blob') as unknown as Blob;
  } finally {
    // Clean up
    document.body.removeChild(tempDiv);
  }
}

/**
 * Create styled HTML content from text
 * @param text - Text content
 * @returns Styled HTML
 */
function createStyledHtml(text: string): string {
  // Convert markdown to HTML
  // No need to escape HTML since we're generating it ourselves
  const htmlContent = convertMarkdownToHtml(text);

  return `
<!DOCTYPE html>
<html>
<head>
  <meta charset="UTF-8">
  <style>
    body {
      font-family: Arial, sans-serif;
      font-size: 12pt;
      line-height: 1.6;
      color: #000;
      background: white;
      margin: 0;
      padding: 0;
    }
    h1 {
      font-size: 24pt;
      font-weight: bold;
      margin-top: 20px;
      margin-bottom: 10px;
    }
    h2 {
      font-size: 18pt;
      font-weight: bold;
      margin-top: 18px;
      margin-bottom: 8px;
    }
    h3 {
      font-size: 16pt;
      font-weight: bold;
      margin-top: 16px;
      margin-bottom: 6px;
    }
    p {
      margin-top: 0;
      margin-bottom: 12px;
    }
    ul, ol {
      margin-top: 0;
      margin-bottom: 12px;
      padding-left: 20px;
    }
    li {
      margin-bottom: 6px;
    }
    strong, b {
      font-weight: bold;
    }
    em, i {
      font-style: italic;
    }
    pre {
      background: #f5f5f5;
      padding: 10px;
      border-radius: 4px;
      overflow-x: auto;
      margin: 10px 0;
      font-family: 'Courier New', monospace;
      font-size: 11pt;
    }
    code {
      font-family: 'Courier New', monospace;
      font-size: 11pt;
      background: #f5f5f5;
      padding: 2px 4px;
      border-radius: 3px;
    }
    table {
      border-collapse: collapse;
      width: 100%;
      margin: 10px 0;
    }
    th, td {
      border: 1px solid #ddd;
      padding: 8px;
      text-align: left;
    }
    th {
      background-color: #f2f2f2;
      font-weight: bold;
    }
  </style>
</head>
<body>
  <div>${htmlContent}</div>
</body>
</html>
  `;
}

/**
 * Convert markdown to HTML (preserving all formatting)
 */
function convertMarkdownToHtml(markdown: string): string {
  if (!markdown) return '';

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
    .replace(/<p><h[1-6]>/g, '<h$1>')
    .replace(/<\/h[1-6]><\/p>/g, '</h$1>');

  return html.trim();
}

/**
 * Filter text to show only main topic-related content
 * @param text - Original text content
 * @returns Filtered text content
 */
function filterPdfContent(text: string): string {
  if (!text) return '';
  return text;
}

/**
 * Create HTML content for PDF printing
 * This generates HTML that can be printed to PDF by the browser
 * @param text - Text content
 * @param filename - Filename
 * @returns HTML content
 */
function createHtmlForPdf(text: string, filename: string = 'document.pdf'): string {
  // Create a printable HTML document
  return `
<!DOCTYPE html>
<html>
<head>
  <meta charset="UTF-8">
  <title>${filename}</title>
  <style>
    @page {
      size: A4;
      margin: 20mm;
    }
    body {
      font-family: Arial, sans-serif;
      font-size: 16pt;
      line-height: 1.6;
      color: #000;
      background: white;
      margin: 0;
      padding: 0;
    }
    pre {
      white-space: pre-wrap;
      word-wrap: break-word;
      margin: 0;
      padding: 0;
    }
  </style>
</head>
<body>
  <pre>${escapeHtml(text)}</pre>
</body>
</html>
  `;
}

/**
 * Escape HTML for PDF content
 * @param text - Text to escape
 * @returns Escaped text
 */
function escapeHtml(text: string): string {
  if (!text) return '';
  return text
    .replace(/&/g, '&')
    .replace(/</g, '<')
    .replace(/>/g, '>')
    .replace(/"/g, '"')
    .replace(/'/g, '&#039;');
}

/**
 * Open print dialog for PDF generation
 * @param htmlContent - HTML content to print
 * @param filename - Filename for download
 */
export function downloadPdf(blob: Blob, filename: string = 'document.pdf') {
  // Create download link
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();

  // Clean up
  setTimeout(() => {
    document.body.removeChild(link);
    URL.revokeObjectURL(url);
  }, 100);
}

/**
 * Get HTML content for preview
 * @param htmlContent - HTML content
 * @returns Data URL
 */
export function getHtmlDataUrl(htmlContent: string): string {
  const blob = new Blob([htmlContent], { type: 'text/html' });
  return URL.createObjectURL(blob);
}