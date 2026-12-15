'use client';

import * as React from 'react';
import { X, FileText, Download } from 'lucide-react';
import { Button } from '@/components/ui/button';

interface PdfViewerProps {
  isOpen: boolean;
  onClose: () => void;
  content: string;
  filename: string;
  onDownload?: () => void;
}

export function PdfViewer({ isOpen, onClose, content, filename, onDownload }: PdfViewerProps) {
  const [pdfUrl, setPdfUrl] = React.useState<string | null>(null);
  const [isDownloading, setIsDownloading] = React.useState(false);

  // Generate PDF when content changes
  React.useEffect(() => {
    if (isOpen && content) {
      const generatePdf = async () => {
        try {
          const { jsPDF } = await import('jspdf');

          // Create PDF
          const pdf = new jsPDF({
            orientation: 'portrait',
            unit: 'mm',
            format: 'a4'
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

          // Add content
          const lines = pdf.splitTextToSize(content, 180);
          let yPosition = 25;

          for (let i = 0; i < lines.length; i++) {
            pdf.text(lines[i], 10, yPosition);
            yPosition += 6;
          }

          // Add page numbers
          pdf.setFontSize(8);
          pdf.text(`Page 1 of 1`, pdf.internal.pageSize.width - 30, pdf.internal.pageSize.height - 10);

          // Create blob URL
          const pdfBytes = pdf.output('arraybuffer');
          const blob = new Blob([pdfBytes], { type: 'application/pdf' });
          const url = URL.createObjectURL(blob);
          setPdfUrl(url);

          // Clean up on unmount
          return () => URL.revokeObjectURL(url);
        } catch (error) {
          console.error('PDF generation error:', error);
          return () => {};
        }
      };

      generatePdf();
      return () => {};
    } else {
      // Clean up when closed
      if (pdfUrl) {
        URL.revokeObjectURL(pdfUrl);
        setPdfUrl(null);
      }
      return () => {};
    }
  }, [isOpen, content, filename]);

  const handleDownload = () => {
    if (onDownload) {
      onDownload();
      return;
    }

    if (!pdfUrl) return;

    setIsDownloading(true);
    try {
      const a = document.createElement('a');
      a.href = pdfUrl;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
    } catch (error) {
      console.error('Download failed:', error);
    } finally {
      setIsDownloading(false);
    }
  };

  if (!isOpen) return null;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 backdrop-blur-sm p-4">
      <div className="relative w-full max-w-4xl h-[90vh] bg-white rounded-lg shadow-2xl flex flex-col overflow-hidden">
        <div className="flex items-center justify-between p-4 border-b bg-gray-50">
          <div className="flex items-center gap-2 overflow-hidden">
            <FileText className="h-5 w-5 text-blue-600 flex-shrink-0" />
            <div className="flex-1 min-w-0">
              <h3 className="text-lg font-semibold truncate" title={filename}>
                {filename}
              </h3>
            </div>
          </div>
          <div className="flex items-center gap-2">
            <Button
              onClick={handleDownload}
              disabled={isDownloading || !pdfUrl}
              className="flex items-center gap-2 bg-blue-600 hover:bg-blue-700"
            >
              {isDownloading ? (
                <>
                  <div className="h-4 w-4 animate-spin rounded-full border-2 border-white border-t-transparent" />
                  <span>Downloading...</span>
                </>
              ) : (
                <>
                  <Download className="h-4 w-4" />
                  <span>Download</span>
                </>
              )}
            </Button>
            <Button
              onClick={onClose}
              variant="ghost"
              size="icon-sm"
              className="h-8 w-8 hover:bg-gray-200"
            >
              <X className="h-5 w-5" />
            </Button>
          </div>
        </div>

        <div className="flex-1 overflow-hidden bg-gray-100">
          {pdfUrl ? (
            <iframe
              src={`${pdfUrl}#toolbar=0&navpanes=0&scrollbar=0&view=FitH`}
              className="w-full h-full border-0"
              allowFullScreen
            />
          ) : (
            <div className="w-full h-full flex items-center justify-center bg-gray-100">
              <div className="flex flex-col items-center gap-3">
                <div className="h-8 w-8 animate-spin rounded-full border-4 border-blue-500 border-t-transparent" />
                <p className="text-sm font-medium">Generating PDF...</p>
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}