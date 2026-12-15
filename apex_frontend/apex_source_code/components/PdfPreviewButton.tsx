"use client";

import { useState, useEffect } from "react";
import { X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { createPdfBlobUrl, downloadFile } from "@/lib/file-converter";
import { generateSmartFilename } from "@/lib/filename-generator";
import { cn } from "@/lib/utils";

interface PdfPreviewButtonProps {
  text: string;
  className?: string;
  filename?: string;
}

export function PdfPreviewButton({ text, className, filename: propFilename = "document.pdf" }: PdfPreviewButtonProps) {
  // Extract filename from content if it contains the PDF_FILENAME marker
  const getFilename = () => {
    // Check if text contains PDF_FILENAME marker
    const filenameMatch = text.match(/pdf_filename:\s*([^\n]+)/i);
    if (filenameMatch && filenameMatch[1]) {
      return filenameMatch[1].trim();
    }
    // Generate smart filename based on content
    return generateSmartFilename(text, propFilename);
  };

  const filename = getFilename();
  const [isPreviewOpen, setIsPreviewOpen] = useState(false);
  const [pdfUrl, setPdfUrl] = useState<string | null>(null);
  const [pdfBlobUrl, setPdfBlobUrl] = useState<string | null>(null);

  // Generate PDF blob URL immediately when component mounts
  useEffect(() => {
    if (text && !pdfBlobUrl) {
      try {
        const url = createPdfBlobUrl(text, filename);
        setPdfBlobUrl(url);
      } catch (error) {
        console.error('Error generating PDF blob URL:', error);
      }
    }
  }, [text]);

  const handleDownload = () => {
    try {
      if (pdfBlobUrl) {
        const a = document.createElement('a');
        a.href = pdfBlobUrl;
        a.download = filename;
        document.body.appendChild(a);
        a.click();
        document.body.removeChild(a);
      }
    } catch (error) {
      console.error('Error downloading PDF:', error);
    }
  };

  const handlePreview = () => {
    if (pdfBlobUrl) {
      setPdfUrl(pdfBlobUrl);
    }
    setIsPreviewOpen(true);
  };

  const handleClosePreview = () => {
    setIsPreviewOpen(false);
    if (pdfUrl) {
      URL.revokeObjectURL(pdfUrl);
      setPdfUrl(null);
    }
  };

  return (
    <>
      <Button
        variant="ghost"
        size="icon"
        className={cn("h-8 w-8 rounded-full transition-colors text-red-500 hover:text-red-600", className)}
        onClick={handlePreview}
        title="Preview and download PDF"
      >
        <svg xmlns="http://www.w3.org/2000/svg" className="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor">
          <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M7 21h10a2 2 0 002-2V9.414a1 1 0 00-.293-.707l-5.414-5.414A1 1 0 0012.586 3H7a2 2 0 00-2 2v14a2 2 0 002 2z" />
          <polyline points="7,10 12,15 17,10" strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" />
        </svg>
      </Button>

      {/* PDF Preview with Split-View Layout */}
      {isPreviewOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 backdrop-blur-sm p-8">
          <div className="flex flex-col w-full max-w-6xl h-[80vh] bg-white rounded-lg shadow-2xl overflow-hidden">
            {/* Header */}
            <div className="flex items-center justify-between p-4 border-b bg-gray-50">
              <div className="flex items-center gap-2 overflow-hidden">
                <svg xmlns="http://www.w3.org/2000/svg" className="h-5 w-5 text-blue-600 flex-shrink-0" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M7 21h10a2 2 0 002-2V9.414a1 1 0 00-.293-.707l-5.414-5.414A1 1 0 0012.586 3H7a2 2 0 00-2 2v14a2 2 0 002 2z" />
                </svg>
                <h3 className="text-lg font-semibold truncate max-w-md" title={filename}>{filename}</h3>
                <span className="text-xs text-gray-500 bg-gray-200 px-2 py-1 rounded">PDF</span>
              </div>
              <div className="flex items-center gap-2">
                <Button
                  onClick={handleDownload}
                  className="flex items-center gap-2 px-4 py-2 bg-blue-600 text-white rounded-lg hover:bg-blue-700 transition-colors"
                >
                  <svg xmlns="http://www.w3.org/2000/svg" className="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M4 16v1a3 3 0 003 3h10a3 3 0 003-3v-1m-4-4l-4 4m0 0l-4-4m4 4V4" />
                  </svg>
                  Download
                </Button>
                <Button
                  onClick={handleClosePreview}
                  variant="ghost"
                  size="icon"
                  className="p-2 hover:bg-gray-100 rounded-lg transition-colors"
                >
                  <X className="h-5 w-5" />
                </Button>
              </div>
            </div>

            {/* Split View Content */}
            <div className="flex flex-1 overflow-hidden">
              {/* Left side - Chat Response */}
              <div className="flex-1 overflow-y-auto p-4 border-r bg-gray-50">
                <div className="prose max-w-none">
                  <div dangerouslySetInnerHTML={{ __html: text.replace(/\n/g, '<br>') }} />
                </div>
              </div>

              {/* Right side - PDF Preview */}
              <div className="flex-1 overflow-hidden">
                {pdfBlobUrl ? (
                  <iframe
                    src={`${pdfBlobUrl}#toolbar=0&navpanes=0&scrollbar=0&view=FitH&zoom=120`}
                    className="w-full h-full border-0"
                    allowFullScreen
                  />
                ) : (
                  <div className="w-full h-full flex items-center justify-center">
                    <div className="text-center text-gray-500">
                      <div className="animate-spin rounded-full h-12 w-12 border-b-2 border-gray-400 mx-auto mb-4"></div>
                      <p>Generating PDF preview...</p>
                    </div>
                  </div>
                )}
              </div>
            </div>

            {/* Footer */}
            <div className="p-3 border-t bg-gray-50 text-xs text-gray-500 flex justify-between">
              <span>Previewing PDF</span>
              <span>Click Download to save</span>
            </div>
          </div>
        </div>
      )}
    </>
  );
}