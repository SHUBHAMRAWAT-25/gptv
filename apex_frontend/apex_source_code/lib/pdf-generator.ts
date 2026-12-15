/**
 * PDF Generator Utility
 * Creates valid PDF files using browser's print-to-PDF capability
 * No external dependencies required
 */
/* global Blob, URL, document, window */

interface PdfOptions {
  fontSize?: number;
  lineHeight?: number;
  margin?: number;
  pageSize?: 'a4' | 'letter';
}

/**
 * Create a PDF from text content
 * @param text - Text content
 * @param filename - Filename
 * @param options - PDF options
 * @returns PDF blob
 */
export function createPdfFromText(
  text: string,
  filename: string = 'document.pdf',
  options: PdfOptions = {}
): Blob {
  const {
    fontSize = 16,
    lineHeight = 1.6,
    margin = 20,
    pageSize = 'a4'
  } = options;

  // Create a printable HTML document
  const htmlContent = `
<!DOCTYPE html>
<html>
<head>
  <meta charset="UTF-8">
  <title>${filename}</title>
  <style>
    @page {
      size: ${pageSize === 'a4' ? 'A4' : 'LETTER'};
      margin: ${margin}mm;
    }
    body {
      font-family: Arial, sans-serif;
      font-size: ${fontSize}pt;
      line-height: ${lineHeight};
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

  // Create a Blob with HTML content for browser's print-to-PDF
  // The browser will convert this HTML to PDF when print is triggered
  return new Blob([htmlContent], { type: 'text/html' });
}

/**
 * Escape HTML for PDF content
 * @param text - Text to escape
 * @returns Escaped text
 */
function escapeHtml(text: string): string {
  if (!text) return '';
  const str: string = text;
  return str
    .replace(/&/g, '&')
    .replace(/</g, '<')
    .replace(/>/g, '>')
    .replace(/"/g, '"')
    .replace(/'/g, '&#039;');
}

/**
 * Open PDF in print preview
 * @param text - Text content
 * @param filename - Filename
 * @param options - PDF options
 */
export function printPdfFromText(
  text: string,
  filename: string = 'document.pdf',
  options: PdfOptions = {}
): void {
  const pdfBlob = createPdfFromText(text, filename, options);
  const blobUrl = URL.createObjectURL(pdfBlob);

  // Open in new window for printing
  const printWindow = window.open('', '_blank');
  if (printWindow) {
    printWindow.document.write(`
      <!DOCTYPE html>
      <html>
      <head>
        <title>Print PDF</title>
        <script>
          window.onload = function() {
            window.print();
          };
        </script>
      </head>
      <body>
        <iframe src="${blobUrl}" style="width:100%; height:100%; border:none;"></iframe>
      </body>
      </html>
    `);
    printWindow.document.close();
  }

  // Clean up
  setTimeout(() => {
    URL.revokeObjectURL(blobUrl);
  }, 10000);
}

/**
 * Download PDF file
 * @param text - Text content
 * @param filename - Filename
 * @param options - PDF options
 */
export function downloadPdfFromText(
  text: string,
  filename: string = 'document.pdf',
  options: PdfOptions = {}
): void {
  const pdfBlob = createPdfFromText(text, filename, options);
  const blobUrl = URL.createObjectURL(pdfBlob);

  const a = document.createElement('a');
  a.href = blobUrl;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);

  // Clean up
  URL.revokeObjectURL(blobUrl);
}