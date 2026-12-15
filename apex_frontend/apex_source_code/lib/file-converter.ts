/**
 * File Converter Utility
 * Converts between different file formats (PDF, TXT, Excel, etc.)
 *
 * Usage:
 * - convertToPdf(text, filename) - Convert text to PDF
 * - convertToTxt(text, filename) - Convert text to TXT
 * - convertToExcel(data, filename) - Convert data to Excel
 * - convertToXml(data, filename) - Convert data to XML
 */

// PDF generation uses browser's built-in print-to-PDF capability
// No external library required

/**
 * Filter text to show only main topic-related content
 * Removes greetings, disclaimers, and other boilerplate text
 * @param text - Original text content
 * @returns Filtered text content
 */
function filterPdfContent(text: string): string {
  if (!text) return '';

  // Split text into lines
  const lines = text.split('\n');

  // Common patterns to filter out - only exact/very specific matches
  const filterPatterns = [
    // Greetings and introductions - exact start patterns
    /^hi\s*,?\s*$/i,
    /^hello\s*,?\s*$/i,
    /^dear\s+/i,
    /^good\s+(morning|afternoon|evening)\s*,?\s*$/i,
    /^thank\s+you\s*,?\s*$/i,
    /^thanks\s+,?\s*$/i,
    /^regards\s*,?\s*$/i,
    /^sincerely\s*,?\s*$/i,
    /^best\s+regards\s*,?\s*$/i,
    /^kind\s+regards\s*,?\s*$/i,

    // Disclaimers and footers - more specific patterns
    /disclaimer/i,
    /copyright/i,
    /confidential/i,
    /this\s+message\s+is\s+confidential/i,
    /if\s+you\s+are\s+not\s+the\s+intended\s+recipient/i,
    /please\s+do\s+not\s+forward/i,
    /thank\s+you\s+for\s+your\s+time/i,
    /thank\s+you\s+for\s+considering/i,
    /please\s+let\s+me\s+know/i,
    /feel\s+free\s+to\s+contact/i,
    /i\s+hope\s+this\s+helps/i,
    /i\s+hope\s+you\s+find\s+this\s+useful/i,
    /please\s+find\s+attached/i,
    /attached\s+is/i,
    /as\s+an\s+ai\s+language\s+model/i,
    /i\s+was\s+designed\s+to/i,
    /please\s+verify/i,
    /please\s+confirm/i,
    /this\s+content\s+was\s+generated/i,
    /ai\s+assistant/i,
    /generated\s+by\s+ai/i,
    /powered\s+by\s+ai/i,

    // Signatures and closings - exact matches only
    /^best\s*,?\s*$/i,
    /^regards\s*,?\s*$/i,
    /^sincerely\s*,?\s*$/i,
    /^thank\s+you\s*,?\s*$/i,
    /^thanks\s*,?\s*$/i,
  ];

  // Track if we've found the main content
  let foundMainContent = false;
  const filteredLines: string[] = [];

  for (const line of lines) {
    const trimmedLine = line.trim();

    // Skip empty lines at the beginning
    if (!foundMainContent && !trimmedLine) continue;

    // Check if this line matches any filter pattern
    const isFiltered = filterPatterns.some(pattern => pattern.test(trimmedLine));

    // If we haven't found main content yet, skip filtered lines
    if (!foundMainContent) {
      if (isFiltered) continue;

      // If line is not filtered and not empty, we've found main content
      if (trimmedLine) {
        foundMainContent = true;
        filteredLines.push(trimmedLine);
      }
      continue;
    }

    // If we've found main content, add non-filtered lines
    if (!isFiltered) {
      filteredLines.push(trimmedLine);
    }
  }

  // Join filtered lines
  let result = filteredLines.join('\n');

  // Remove multiple consecutive blank lines
  result = result.replace(/\n{3,}/g, '\n\n');

  // Remove trailing whitespace
  result = result.trim();

  // Ensure we have some content - if filtering removed everything, return original
  if (!result) {
    return text;
  }

  return result;
}

/**
 * Convert text to PDF using browser's print-to-PDF capability
 * Opens a new window with the content and triggers print
 * @param text - Text content
 * @param filename - Optional filename
 * @param skipFiltering - Optional flag to skip content filtering
 */
/**
 * Create PDF from text and return a blob URL for preview
 * @param text - Text content
 * @param filename - Optional filename
 * @param skipFiltering - Optional flag to skip content filtering
 * @returns Blob URL for the PDF content
 */
function createPdfBlobUrl(text: string, filename: string = 'document.pdf', skipFiltering: boolean = false): string {
  // Filter text to show only main topic-related content (optional)
  const contentToUse = skipFiltering ? text : (filterPdfContent(text) || text);

  // Create HTML content for PDF
  const htmlContent = createHtmlForPdf(contentToUse);
  
  // Create a Blob with the HTML content
  const blob = new Blob([htmlContent], { type: 'text/html' });
  const blobUrl = URL.createObjectURL(blob);
  
  return blobUrl;
}

/**
 * Create PDF from text and open in preview modal
 * @param text - Text content
 * @param filename - Optional filename
 * @param skipFiltering - Optional flag to skip content filtering
 */
function createPdfFromText(text: string, filename: string = 'document.pdf', skipFiltering: boolean = false): void {
  const blobUrl = createPdfBlobUrl(text, filename, skipFiltering);
  previewFileUrl(blobUrl, filename, 'pdf');
}

/**
 * Download PDF using browser's print-to-PDF capability
 * Creates a printable HTML page and triggers download
 * @param text - Text content
 * @param filename - Optional filename
 * @param skipFiltering - Optional flag to skip content filtering
 */
function downloadPdf(text: string, filename: string = 'document.pdf', skipFiltering: boolean = false): void {
  // Filter text to show only main topic-related content (optional)
  const contentToUse = skipFiltering ? text : (filterPdfContent(text) || text);

  // Create HTML content for PDF
  const htmlContent = createHtmlForPdf(contentToUse);
  
  // Create a Blob with the HTML content
  const blob = new Blob([htmlContent], { type: 'text/html' });
  const url = URL.createObjectURL(blob);
  
  // Create a temporary link and trigger download
  // Note: This will open the HTML in the browser, which can then be saved as PDF
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  URL.revokeObjectURL(url);
}

/**
 * Create HTML content for PDF generation
 * This creates a printable HTML page
 * @param text - Text content
 * @returns HTML content
 */
function createHtmlForPdf(text: string): string {
  return `
  <!DOCTYPE html>
  <html>
  <head>
    <meta charset="UTF-8">
    <style>
      body {
        font-family: Arial, sans-serif;
        font-size: 16px;
        line-height: 1.6;
        margin: 20mm;
        color: #000;
        background: white;
        overflow: auto;
      }
      @page {
        size: A4;
        margin: 15mm;
      }
      @media print {
        body {
          margin: 0;
          overflow: visible;
        }
        .page-break {
          page-break-after: always;
        }
      }
      pre {
        white-space: pre-wrap;
        word-wrap: break-word;
        overflow: visible;
      }
    </style>
  </head>
  <body>
    <pre>${escapeHtmlForPdf(text)}</pre>
  </body>
  </html>
  `;
}

/**
 * Escape HTML for PDF content
 * @param text - Text to escape
 * @returns Escaped text
 */
function escapeHtmlForPdf(text: string): string {
  // Simple HTML escape without DOM
  return text
    .replace(/&/g, '&')
    .replace(/</g, '<')
    .replace(/>/g, '>')
    .replace(/"/g, '"')
    .replace(/'/g, '&#039;');
}


/**
 * Create a simple PDF structure manually
 * This creates a minimal PDF that can be displayed in browsers
 * @param text - Text content
 * @param filename - Filename for display
 * @returns PDF content as string
 */
// Unused function - kept for reference
// function createSimplePdfStructure(text: string, filename: string): string {
//   // PDF header
//   const pdfHeader = '%PDF-1.4\n';
//
//   // We need to build the PDF with proper object references
//   // First, let's create the content stream (Object 4)
//   const textStream = createTextStream(text);
//   const textStreamObj = `4 0 obj\n<< /Length ${textStream.length} >>\nstream\n${textStream}\nendstream\nendobj\n`;
//
//   // Object 5: Font (Helvetica)
//   const font = '5 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n';
//
//   // Object 3: Page content
//   const pageContent = `3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595.28 841.89] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>\nendobj\n`;
//
//   // Object 2: Pages
//   const pages = '2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n';
//
//   // Object 1: Catalog
//   const catalog = '1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n';
//
//   // Calculate byte offsets for XREF
//   let offset = pdfHeader.length;
//   const offsets: number[] = [0, offset]; // Object 0 (free) and Object 1 start
//
//   const objects = [catalog, pages, pageContent, textStreamObj, font];
//   for (const obj of objects) {
//     offset += obj.length;
//     offsets.push(offset);
//   }
//
//   // Build XREF table
//   let xref = 'xref\n0 6\n';
//   xref += '0000000000 65535 f \n'; // Object 0 (free)
//   for (let i = 1; i <= 5; i++) {
//     xref += `${offsets[i].toString().padStart(10, '0')} 00000 n \n`;
//   }
//
//   // Trailer
//   const trailer = `trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n${offsets[5]}\n%%EOF`;
//
//   return `${pdfHeader}${catalog}${pages}${pageContent}${textStreamObj}${font}${xref}${trailer}`;
// }

/**
 * Create text stream for PDF content with page breaks
 * @param text - Text content
 * @returns PDF text stream
 */
// Unused function - kept for reference
// function createTextStream(text: string): string {
//   // This function is no longer used - we now use HTML-based PDF generation
//   return '';
// }


/**
 * Escape special characters in PDF strings
 * @param text - Text to escape
 * @returns Escaped text
 */
// Unused function - kept for reference
// function escapePdfString(text: string): string {
//   // This function is no longer used - we now use HTML-based PDF generation
//   return text;
// }

/**
 * Format XREF entry
 * @param offset - Byte offset
 * @param length - Length of object
 * @returns Formatted XREF entry
 */
// Unused function - kept for reference
// function formatXrefEntry(offset: number, length: number): string {
//   // This function is no longer used - we now use HTML-based PDF generation
//   return '';
// }

/**
 * Convert text to TXT file
 * @param text - Text content
 * @param filename - Optional filename
 * @returns Blob - TXT blob
 */
function createTxtFromText(text: string, filename: string = 'document.txt'): Blob {
  // Clean up the text for plain text format
  const cleanText = convertMarkdownToText(text);
  return new Blob([cleanText], { type: 'text/plain' });
}

/**
 * Convert data to Excel file (CSV format)
 * @param data - Data to convert (can be text or structured data)
 * @param filename - Optional filename
 * @returns Blob - Excel (CSV) blob
 */
function createExcelFromData(data: string | any, filename: string = 'document.csv'): Blob {
  let csvContent: string;

  if (typeof data === 'string') {
    // If data is text, convert it to CSV format
    const cleanText = convertMarkdownToText(data);
    // Simple CSV format with one column
    csvContent = cleanText.split('\n').map((line: string) => `"${line.replace(/"/g, '""')}"`).join('\n');
  } else {
    // For non-string data, convert to JSON string
    csvContent = JSON.stringify(data, null, 2);
  }

  return new Blob([csvContent], { type: 'text/csv' });
}

/**
 * Convert data to XML file
 * @param data - Data to convert (can be text or structured data)
 * @param filename - Optional filename
 * @returns Blob - XML blob
 */
function createXmlFromData(data: string | any, filename: string = 'document.xml'): Blob {
  let xmlContent: string;

  if (typeof data === 'string') {
    // If data is text, wrap it in XML tags
    const cleanText = convertMarkdownToText(data);
    xmlContent = `<?xml version="1.0" encoding="UTF-8"?>\n<document>\n<content>${cleanText.replace(/&/g, '&').replace(/</g, '<').replace(/>/g, '>')}</content>\n</document>`;
  } else {
    // If data is structured, convert to XML
    const convertToXml = (obj: any, level: number = 0): string => {
      let xml = '';
      for (const key in obj) {
        if (obj.hasOwnProperty(key)) {
          const value = obj[key];
          const indent = '  '.repeat(level + 1);
          if (typeof value === 'object' && value !== null) {
            xml += `${indent}<${key}>\n${convertToXml(value, level + 1)}\n${indent}</${key}>\n`;
          } else {
            xml += `${indent}<${key}>${String(value).replace(/&/g, '&').replace(/</g, '<').replace(/>/g, '>')}</${key}>\n`;
          }
        }
      }
      return xml;
    };

    xmlContent = `<?xml version="1.0" encoding="UTF-8"?>\n<root>\n${convertToXml(data)}\n</root>`;
  }

  return new Blob([xmlContent], { type: 'application/xml' });
}

/**
 * Convert markdown to plain text
 * @param markdown - Markdown content
 * @returns Plain text content
 */
function convertMarkdownToText(markdown: string): string {
  // Remove markdown code blocks
  let text = (markdown as any)
    .replace(/```[\s\S]*?```/g, '')
    .replace(/`([^`]+)`/g, '$1');

  // Remove inline markdown formatting - process in specific order
  // First remove bold/italic combinations
  text = (text as any)
    .replace(/\*\*\*(.*?)\*\*\*/g, '$1')  // Bold italic ***text***
    .replace(/__(.*?)__/g, '$1')          // Bold _text_
    .replace(/\*\*(.*?)\*\*/g, '$1')      // Bold **text**
    .replace(/__(.*?)__/g, '$1')          // Bold _text_ (again for cases like **_text_**)
    .replace(/\*\*(.*?)\*\*/g, '$1')      // Bold **text** (again for nested cases)
    .replace(/~~(.*?)~~/g, '$1');         // Strikethrough ~~text~~

  // Remove italic markers - be careful to avoid false positives
  // Only remove * when it's clearly marking italic text (not part of other syntax)
  text = (text as any)
    .replace(/\*([^*\n]+?)\*/g, '$1');    // Italic *text*

  // Remove links and images
  text = (text as any)
    .replace(/!\[.*?\]\(.*?\)/g, '')  // Images
    .replace(/\[(.*?)\]\(.*?\)/g, '$1'); // Links

  // Remove heading markers but keep the text
  text = (text as any)
    .replace(/^#\s+/gm, '')           // H1
    .replace(/^##\s+/gm, '')          // H2
    .replace(/^###\s+/gm, '')         // H3
    .replace(/^####\s+/gm, '')        // H4
    .replace(/^#####\s+/gm, '')       // H5
    .replace(/^######\s+/gm, '');     // H6

  // Remove list markers
  text = (text as any)
    .replace(/^\s*[-*+]\s+/gm, '')    // Unordered lists
    .replace(/^\s*\d+\.\s+/gm, '')   // Ordered lists
    .replace(/^\s*[0-9]+\.\s+/gm, ''); // Ordered lists with numbers

  // Remove blockquote markers
  text = (text as any)
    .replace(/^>\s+/gm, '');

  // Clean up any remaining markdown syntax
  text = (text as any)
    .replace(/\*\*/g, '')  // Remove any remaining **
    .replace(/\*/g, '')    // Remove any remaining *
    .replace(/_/g, '');    // Remove any remaining _

  // Clean up multiple newlines
  text = (text as any)
    .replace(/\n{3,}/g, '\n\n');

  return text.trim();
}

/**
 * Download file directly
 * @param blob - File blob
 * @param filename - Filename for download
 */
function downloadFile(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);

  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  URL.revokeObjectURL(url);
}

/**
 * Get file data URL
 * @param blob - File blob
 * @returns Data URL
 */
function getFileDataUrl(blob: Blob): string {
  return URL.createObjectURL(blob);
}

/**
 * Preview file in modal
 * @param fileUrl - URL of the file to preview
 * @param filename - Filename for display
 * @param fileType - Type of file (pdf, txt, csv, xml)
 */
function previewFileUrl(fileUrl: string, filename: string, fileType: 'pdf' | 'txt' | 'csv' | 'xml' = 'pdf') {
  const modalId = 'file-preview-modal';

  // Remove existing modal if present
  const existingModal = document.getElementById(modalId);
  if (existingModal) existingModal.remove();

  // Create modal
  const modal = document.createElement('div');
  modal.id = modalId;
  modal.className = 'fixed inset-0 z-50 flex items-center justify-center bg-black/50 backdrop-blur-sm';

  // Get file icon based on type
  const getFileIcon = (type: string) => {
    switch (type) {
      case 'pdf':
        return `<svg xmlns="http://www.w3.org/2000/svg" class="h-5 w-5 text-red-600 flex-shrink-0" fill="none" viewBox="0 0 24 24" stroke="currentColor"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M7 21h10a2 2 0 002-2V9.414a1 1 0 00-.293-.707l-5.414-5.414A1 1 0 0012.586 3H7a2 2 0 00-2 2v14a2 2 0 002 2z" /><polyline points="7,10 12,15 17,10" stroke-linecap="round" stroke-linejoin="round" stroke-width="2" /></svg>`;
      case 'txt':
        return `<svg xmlns="http://www.w3.org/2000/svg" class="h-5 w-5 text-blue-600 flex-shrink-0" fill="none" viewBox="0 0 24 24" stroke="currentColor"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M9 12h6m-6 4h6m2 5H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z" /></svg>`;
      case 'csv':
      case 'xml':
        return `<svg xmlns="http://www.w3.org/2000/svg" class="h-5 w-5 text-green-600 flex-shrink-0" fill="none" viewBox="0 0 24 24" stroke="currentColor"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M9 17v-2m3 2v-4m3 4v-6m2 10H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z" /></svg>`;
      default:
        return `<svg xmlns="http://www.w3.org/2000/svg" class="h-5 w-5 text-gray-600 flex-shrink-0" fill="none" viewBox="0 0 24 24" stroke="currentColor"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M9 12h6m-6 4h6m2 5H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z" /></svg>`;
    }
  };

  // Get file type name for display
  const getFileTypeName = (type: string) => {
    switch (type) {
      case 'pdf': return 'PDF';
      case 'txt': return 'TXT';
      case 'csv': return 'CSV (Excel)';
      case 'xml': return 'XML';
      default: return 'File';
    }
  };

  // Render appropriate preview based on file type
  const getPreviewContent = (type: string) => {
    switch (type) {
      case 'pdf':
        return `<iframe src="${fileUrl}#toolbar=0&navpanes=0&scrollbar=0&view=FitH&zoom=120" class="w-full h-full border-0" allowfullscreen></iframe>`;
      case 'txt':
      case 'csv':
      case 'xml':
        return `<div class="w-full h-full overflow-auto p-4 bg-white"><pre class="text-sm whitespace-pre-wrap">${escapeHtml(fileUrl)}</pre></div>`;
      default:
        return `<div class="w-full h-full flex items-center justify-center text-gray-500">Unsupported preview type</div>`;
    }
  };

  // Escape HTML to prevent XSS
  function escapeHtml(text: string): string {
    const div = document.createElement('div');
    div.textContent = text;
    return div.innerHTML;
  }

  modal.innerHTML = `
    <div class="relative w-full max-w-4xl h-[90vh] bg-white rounded-lg shadow-2xl flex flex-col">
      <div class="flex items-center justify-between p-4 border-b bg-gray-50">
        <div class="flex items-center gap-2 overflow-hidden">
          ${getFileIcon(fileType)}
          <h3 class="text-lg font-semibold truncate max-w-md" title="${filename}">${filename}</h3>
          <span class="text-xs text-gray-500 bg-gray-200 px-2 py-1 rounded">${getFileTypeName(fileType)}</span>
        </div>
        <div class="flex items-center gap-2">
          <button onclick="window.downloadFileFromModal()" class="flex items-center gap-2 px-4 py-2 bg-blue-600 text-white rounded-lg hover:bg-blue-700 transition-colors">
            <svg xmlns="http://www.w3.org/2000/svg" class="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor">
              <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M4 16v1a3 3 0 003 3h10a3 3 0 003-3v-1m-4-4l-4 4m0 0l-4-4m4 4V4" />
            </svg>
            Download
          </button>
          <button onclick="window.closeFilePreviewModal()" class="p-2 hover:bg-gray-100 rounded-lg transition-colors">
            <svg xmlns="http://www.w3.org/2000/svg" class="h-5 w-5" fill="none" viewBox="0 0 24 24" stroke="currentColor">
              <path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M6 18L18 6M6 6l12 12" />
            </svg>
          </button>
        </div>
      </div>
      <div class="flex-1 overflow-hidden bg-gray-100">
        ${getPreviewContent(fileType)}
      </div>
      <div class="p-3 border-t bg-gray-50 text-xs text-gray-500 flex justify-between">
        <span>Previewing ${getFileTypeName(fileType)}</span>
        <span>Click Download to save</span>
      </div>
    </div>
  `;

  document.body.appendChild(modal);

  // Add global functions for modal controls
  (window as any).closeFilePreviewModal = () => {
    modal.remove();
  };

  (window as any).downloadFileFromModal = () => {
    const a = document.createElement('a');
    a.href = fileUrl;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
  };
}

// Export all public functions
export {
  createPdfFromText,
  createPdfBlobUrl,
  createTxtFromText,
  createExcelFromData,
  createXmlFromData,
  downloadFile,
  getFileDataUrl,
  previewFileUrl,
  convertMarkdownToText,
  filterPdfContent
};